"""By every way in one gets the answer that the database gives when it is asked itself: Brains that core/sql/access/tests/invented.py throws, asked over the network.

    core/tests/run --only core/tests/every-way                               a run of some three minutes, other Brains each time
    python3 core/tests/every-way/every_way.py --seed 7 --only "steps 31"     this one Brain again, as a fault names it

Twelve things are done in each Brain one after another, each by a request of whoever does it: what the database would let be done is done, and nothing else. After each everybody is asked anew: what they open, may change, find and count, and what is told of
it. A person comes by a browser, by the key of their machine and by that key at /mcp; an agent by the key of a program at /mcp, and by the key of a job. Whoever has ended is let in by none of them. One
copy of the API is asked what another one wrote. Whether the database itself is right is tried in core/sql/access/tests; here it is that each way tells it who comes, and that nothing it holds back gets out on the way.
One file, longer than most: what is done in a Brain, by which way, and what each must then see is one round, and none of the three says anything alone."""

import argparse
import hashlib
import json
import random
import sys
import threading
import time
import urllib.parse
import uuid
from typing import NamedTuple

from core.api.keys import our_keys, sign
from core.api.signin import login
from core.api.signin.forms import Login, Way
from core.sql.access.tests import invented
from core.tests import brain
from shared import postgres

COPIES, AT_ONCE, SHOWN, STEPS, TRIES = 4, 4, 5, 12, 30         # few at once: on a busy machine many would all be left half done, and only a Brain at its end counts
SECONDS_MORE = 40                                           # a Brain that was begun in time may take so long to its end
ALL = "00000000-0000-0000-0000-000000000001"
RIGHTS, LIMITS = ("see", "change", "keep"), ("at_most_nothing", "at_most_see", "at_most_change")
BY = {"a browser": "browser", "the key of a machine": "machine", "the key of a machine at /mcp": "machine", "the key of a program at /mcp": "program", "the key of a job": "job"}      # as tried.comes has it
REFUSED = {(403, "not_allowed"), (404, "not_found"), (409, "last_keeper")}          # any other no is a fault: what can never be is not sent
LATER = (429, 503)                                          # too much at one time: nothing was done, and it is asked again

# What a sign-in and a program let in would have left: a way in for each person, and for each agent the way its person came by. And each job was begun
LET_IN = """
CREATE FUNCTION tried.let_in(people jsonb, agents jsonb) RETURNS void LANGUAGE plpgsql SET session_replication_role = replica AS $$
BEGIN
  INSERT INTO pass (key, account, until, said) SELECT p.key, p.id, 'infinity', jsonb_build_object('way', p.way, 'since', now()) FROM jsonb_to_recordset(people) p(id uuid, key text, way jsonb);
  INSERT INTO pass (key, account, until, said) SELECT encode(sha256(convert_to('program:' || a.id, 'UTF8')), 'hex'), a.id, 'infinity', jsonb_build_object('program', jsonb_build_object('way', a.key, 'given', '{"change": true}'::jsonb))
    FROM jsonb_to_recordset(agents) a(id uuid, key text) ON CONFLICT (key) DO UPDATE SET said = excluded.said;
  INSERT INTO cursor (reader, what, value) SELECT DISTINCT a.person, 'job', jsonb_build_object('began', now()) FROM jsonb_to_recordset(agents) a(person uuid);
END$$"""
# What the database itself says to who comes so: which of these they see, and 2 when they may change it. What is left out they do not see
ANSWERS = """
CREATE FUNCTION tried.answers(b text, who text, by text, names jsonb) RETURNS TABLE (name text, sees int) LANGUAGE plpgsql AS $$
BEGIN
  PERFORM tried.comes(b, who, by);
  RETURN QUERY SELECT n, 1 + a.may_change::int FROM jsonb_array_elements_text(names) n JOIN core_access(ARRAY(SELECT tried.id(b, x) FROM jsonb_array_elements_text(names) x)) a ON a.id = tried.id(b, n);
  PERFORM tried.goes();
END$$;
GRANT EXECUTE ON FUNCTION tried.answers TO core_app"""


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--seed", type=int, default=random.randrange(10**6), help="the same seed, the same Brains")
    options.add_argument("--minutes", type=float, default=3, help="after so many no Brain is begun: core/tests/run stops a test after ten")
    options.add_argument("--only", help="one Brain, as a fault names it")
    asked = options.parse_args()
    print("seed %d" % asked.seed, flush=True)
    came = Came()
    with brain.whole("every_way", COPIES) as here:
        for text in (invented.SQL, LET_IN, ANSWERS): here.owner.execute(text)
        api = postgres.connect(dbname=here.database)
        api.execute("SET SESSION AUTHORIZATION core_app")
        began = time.monotonic()
        # the Group of the whole Brain is one in a database, so the Brains that have it come last, and one after another
        for kind, at_once, part in ("steps", AT_ONCE, 0.6), ("whole", 1, 1):
            if kind == "whole": here.owner.execute("SELECT tried.alone()")
            brains, until = Brains(kind, asked), began + asked.minutes * 60 * part
            workers = [threading.Thread(target=work, args=(here, api, brains, came, until), daemon=True) for _ in range(at_once)]
            for worker in workers: worker.start()
            for worker in workers: worker.join()
        api.close()
    print("%d Brains to their end, %d requests, in %d seconds" % (came.brains, came.requests, time.monotonic() - began))
    for fault in came.wrong[:SHOWN]: print("\n%s\n  again: --seed %d --only \"%s\"" % (fault, asked.seed, fault.partition(":")[0]))
    if not came.brains: print("no Brain came to its end, so nothing is proved")
    return min(len(came.wrong), 100) or int(not came.brains)


class Came:
    def __init__(self): self.brains, self.requests, self.wrong, self.one = 0, 0, [], threading.Lock()


class Brains:
    """Thrown ones, for many who take the next one. No Package is in them: what comes by one is not asked here."""
    def __init__(self, kind, asked): self.kind, self.seed, self.only, self.number, self.one = kind, asked.seed, asked.only, -1, threading.Lock()

    def next(self):
        """-> a case, and the dice by which it goes on"""
        with self.one: self.number += 1
        name = self.only or "%s %d" % (self.kind, self.number)
        if self.only and (self.number or not name.startswith(self.kind)): return None
        dice = invented.dice_of(self.seed, name)
        return {**invented.thrown(dice, name, whole=self.kind == "whole", package=False), "jobs": {}}, dice        # so each agent is at a job at its person


def work(here, api, brains, came, until):
    while time.monotonic() < until and (thrown := brains.next()):
        case, dice = thrown
        one, wrong = Invented(here, api, case, dice, until + SECONDS_MORE), None
        try: whole = one.goes()
        except Exception as error: whole, wrong = False, "%s: after %d things done: %s" % (case["brain"], one.done, error if isinstance(error, Differs) else "the test itself, %s: %s" % (type(error).__name__, error))
        with came.one:
            came.brains += whole
            came.requests += one.requests
            if wrong: came.wrong.append(wrong)


class Differs(Exception):
    """An answer that is not the one of the database."""


class Comes(NamedTuple):
    """Somebody by one way in."""
    who: str
    way: str
    headers: dict

    @property
    def at_mcp(self): return self.way.endswith("at /mcp")

    @property
    def by(self): return BY[self.way]

    def __str__(self): return "%s by %s" % (self.who, self.way)


class Invented:
    """One Brain, from its first question to its last."""
    def __init__(self, here, api, case, dice, until):
        self.here, self.api, self.case, self.dice, self.until = here, api, case, dice, until
        self.name, self.requests, self.done = case["brain"], 0, 0
        self.made = {case["all"]: ALL} if "all" in case else {}         # what the core gave an id itself
        self.places = {}                                                # where each goes on hearing what is new

    def id(self, name): return self.made.get(name) or str(uuid.UUID(hashlib.md5(("%s/%s" % (self.name, name)).encode()).hexdigest()))          # as tried.id has it

    def goes(self):
        """-> whether there was time for all of it"""
        if "all" in self.case: self.here.owner.execute("SELECT tried.clear()")
        self.here.owner.execute("SELECT tried.fill(%s::jsonb)", (json.dumps([self.case]),))
        self.made.update(self.here.owner.execute("SELECT name, id::text FROM tried.called WHERE brain = %s", (self.name,)).fetchall())
        self.comers = self.lets_in()
        self.asks_all()
        while self.done < STEPS:
            if time.monotonic() > self.until: return False
            if not self.does_one(): break                   # nobody can do anything any more
            self.done += 1
            self.asks_all()
        return True

    # ---- who comes, and how

    def lets_in(self):
        """Everybody, by each way there is for them."""
        now, people, agents, comers = int(time.time()), [], [], []
        machine, api = our_keys.keys_from(machine_signing=str(self.here.folder / "machine")).machine_signing, self.here.keys.signing

        def by_key(who, way, signs, **says):
            key = sign.sign({"id": str(uuid.uuid4()), "until": now + 3500, **says}, signs.of("key"))
            comers.append(Comes(who, way, {**brain.EDGE, "Authorization": "Bearer " + key}))

        for name, kind, person, *_ in self.case["nodes"]:
            id = self.id(name)
            if kind == "User":
                way = Way("open", brain.HOUSE["id"], brain.HOUSE["issuers"][0], id, brain.address_of(id), None, False)
                people.append({"id": id, "key": hashlib.sha256(id.encode()).hexdigest(), "way": way._asdict()})
                cookie = login.cookie_for(self.here.host, Login(uuid.uuid4().hex, id, way, now, True, False, None, now + 86400)).partition(";")[0]
                comers.append(Comes(name, "a browser", {**brain.EDGE, "Cookie": cookie, "Origin": brain.ORIGIN_OF["main"]}))
                for way in "the key of a machine", "the key of a machine at /mcp": by_key(name, way, machine, kind="machine", account=id)
            elif kind == "Program":
                whose = self.id(person)
                agents.append({"id": id, "person": whose, "key": hashlib.sha256(whose.encode()).hexdigest()})
                by_key(name, "the key of a program at /mcp", api, kind="program", account=id, by=id, acts_for=whose)
                by_key(name, "the key of a job", api, kind="job", account=whose, by=id, job=whose, session=self.id("Session " + name))
        self.here.owner.execute("SELECT tried.let_in(%s::jsonb, %s::jsonb)", (json.dumps(people), json.dumps(agents)))
        return comers

    def sends(self, comes, method, path, body=None):
        """-> (status, what was said). The refusal of a Tool is one like any other."""
        for turn in range(20):
            self.requests += 1
            answer = self.here.ask(method, path, body, comes.headers, copy=self.requests % COPIES)
            status, said = answer.status, answer.body
            if path == "/mcp" and status == 200:
                result = said.get("result")
                if result is None or "structuredContent" not in result: return 500, said           # the protocol itself was not understood
                status, said = result["structuredContent"]["status"] if result["isError"] else 200, result["structuredContent"]
            if status not in LATER: break
            time.sleep(0.1 * turn)
        return status, said

    def calls(self, comes, tool, **inputs): return self.sends(comes, "POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": inputs}})

    def reads(self, comes, tool, address, inputs, query):
        """The same question as a Tool and as an address."""
        status, said = self.calls(comes, tool, **inputs) if comes.at_mcp else self.sends(comes, "GET", address + "?" + urllib.parse.urlencode(query))
        if status != 200: raise Differs("%s asks %s: %s %s" % (comes, tool, status, said))
        return said

    # ---- asked

    def asks_all(self):
        ended = {name for name, in self.here.owner.execute("SELECT c.name FROM tried.called c JOIN node n ON n.id = c.id WHERE c.brain = %s AND n.ended IS NOT NULL", (self.name,)).fetchall()}
        self.gone = ended | {agent for agent, _, person, *_ in self.case["nodes"] if person in ended}
        notes, groups = ([name for name, one, *_ in self.case["nodes"] if one == kind and not name.startswith("Home ")] for kind in ("Note", "Group"))
        for comes in self.comers:
            if comes.who in self.gone:
                self.is_let_in_no_more(comes)
                continue
            sees = dict(self.api.execute("SELECT name, sees FROM tried.answers(%s, %s, %s, %s::jsonb)", (self.name, comes.who, comes.by, json.dumps(notes + groups))).fetchall())
            if comes.by == "job": self.asks_at_a_job(comes, notes + groups, sees)
            else: self.asks(comes, notes, groups, sees, ended)

    def is_let_in_no_more(self, comes):
        if comes.at_mcp: status, said = self.sends(comes, "POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
        else: status, said = self.sends(comes, "GET", "/v1/bytes/" + self.id(comes.who) if comes.way == "the key of a job" else "/v1/whoami")
        if status != 401: raise Differs("%s, who has ended: %s %s" % (comes, status, said))

    def asks_at_a_job(self, comes, names, sees):
        """Of a job this says only what it opens: all else its key may ask needs a Package that says what the job is."""
        came = {name: self.sends(comes, "GET", "/v1/bytes/" + self.id(name))[0] for name in names}
        self.same(comes, "opens", came, {name: 200 if name in sees else 404 for name in names})

    def asks(self, comes, notes, groups, sees, ended):
        ids, by_id = [self.id(name) for name in notes + groups], {self.id(name): name for name in notes + groups}
        said = self.reads(comes, "open_many", "/v1/nodes", {"nodes": ids}, {"ids": ",".join(ids)})
        self.same(comes, "opens, and may change", {by_id[one["id"]]: 1 + one["may_change"] for one in said["nodes"]}, sees)
        for kind, names in ("Note", notes), ("Group", groups):
            found, listed = self.finds(comes, kind), {name for name in names if name in sees and name not in ended}
            self.same(comes, "finds by the Kind " + kind, {by_id[id] for id in found if id in by_id}, listed)
            # the Groups that they and their agents have for themselves are drawn in no Brain
            own = {self.id(group) for group, of_kind, whose, *_ in self.case["nodes"] if of_kind == "Group" and whose in {comes.who, *self.agents_of(comes.who)}}
            self.same(comes, "finds of other Brains, or of somebody alone", sorted(set(found) - {*ids, ALL, *own}), [])
        where = {"kind": "Note"}
        self.same(comes, "counts", self.reads(comes, "count", "/v1/tally", {"where": where}, {"where": json.dumps(where)})["counted"], sum(name in sees and name not in ended for name in notes))
        # what is told of a Note names nothing they do not see: no Group it lies in too, and no history of it
        hidden, note_ids = [name for name in notes + groups if name not in sees and self.id(name) != ALL], {self.id(name) for name in notes}
        for one in [*said["nodes"], *self.hears(comes)]:
            if one.get("node", one["id"]) not in note_ids: continue
            text = json.dumps(one)
            self.same(comes, "is told beside a Note of", [name for name in hidden if self.id(name) in text], [])

    def agents_of(self, person): return [name for name, kind, whose, *_ in self.case["nodes"] if kind == "Program" and whose == person]

    def finds(self, comes, kind):
        found, after = [], {}
        while True:
            said = self.reads(comes, "find", "/v1/find", {"kind": kind, **after}, {"kind": kind, **after})
            found += [one["id"] for one in said["nodes"]]
            if "next" not in said: return found
            after = {"after": said["next"]}

    def hears(self, comes):
        """What is new for them since they were asked last."""
        place = self.places.get(comes[:2])
        said = self.reads(comes, "changes", "/v1/changes", {"after": place} if place else {}, {"place": place} if place else {})
        self.places[comes[:2]] = said["place"]
        return said["changes"]

    def same(self, comes, asks, came, should):
        if came != should: raise Differs("%s %s: %s, by the database %s" % (comes, asks, came, should))

    # ---- done

    def does_one(self):
        """Something that somebody tries by one of their ways, mostly what they may. Whether it passes the database says before, and nothing of that is kept."""
        for _ in range(10):
            ways = [comes for comes in self.comers if comes.by != "job" and comes.who not in self.gone]
            if not ways: return False
            comes = self.dice.choice(ways)
            tries = [invented.an_act(self.dice, self.case, comes.who, "New%d" % self.done, comes.by) for _ in range(TRIES)]
            would = self.api.execute("SELECT t.nth, tried.act(%s, t.act, false) FROM jsonb_array_elements(%s::jsonb) WITH ORDINALITY t(act, nth) ORDER BY t.nth", (self.name, json.dumps(tries))).fetchall()
            wanted = int(self.dice.random() < 0.8)
            for nth, passes in would:
                if passes == wanted:
                    self.does(comes, tries[nth - 1], bool(passes))
                    return True
        return False

    def does(self, comes, step, passes):
        act, what = step["act"], self.id(step.get("what"))
        if act == "move":                                   # nobody has a door for it, so it is done as invented.sql does it
            [(came,)] = self.api.execute("SELECT tried.act(%s, %s::jsonb, true)", (self.name, json.dumps(step))).fetchall()
            if (came == 1) != passes: raise Differs("%s moves a Group: %s, and before it was %s" % (comes, came, passes))
            return
        if step.get("what") == comes.who: came = [self.sends(comes, "POST", "/api/auth/end", {})]          # an Account is ended by its person, at a browser
        else: came = [self.calls(comes, "write", ops=[op]) if comes.at_mcp else self.sends(comes, "POST", "/v1/batch", {"ops": [op]}) for op in self.ops(step, what)]
        passed = [said for status, said in came if status == 200]
        strange = [(status, said) for status, said in came if status != 200 and (status, isinstance(said, dict) and said.get("reason")) not in REFUSED]
        if strange or bool(passed) != passes: raise Differs("%s does %s: %s, by the database it %s" % (comes, step, came, "passes" if passes else "is refused"))
        if passed and act in ("make", "write"):
            self.made[step["other"]] = id = passed[0]["results"][0]["id"]
            self.here.owner.execute("INSERT INTO tried.called VALUES (%s, %s, %s)", (self.name, step["other"], id))
            invented.makes(self.case, step)

    def ops(self, step, what):
        """What is sent for it, each in a request of its own. Who takes a Right back need not know which it is, so each is tried."""
        act, to, other, right = step["act"], self.id(step.get("to")), self.id(step.get("other")), step.get("right")
        link = lambda op, src, dst, kind: {"op": op, "src": src, "dst": dst, "kind": kind}
        if act == "give":       return [link("link", other, what, RIGHTS[right - 1])]
        if act == "take":       return [link("unlink", other, what, kind) for kind in RIGHTS]
        if act == "limit":      return [link("link", other, what, LIMITS[right])]
        if act == "lift":       return [link("unlink", other, what, kind) for kind in LIMITS]
        if act == "share":      return [link("link", what, to, "lies_in")]
        if act == "take_out":   return [link("unlink", what, to, "lies_in")]
        if act == "close":      return [{"op": "close", "group": what, "closed": step["closed"]}]
        if act == "end":        return [{"op": "end", "id": what}]
        if act == "bring_back": return [{"op": "bring_back", "id": what}]
        if act in ("make", "write"):                        # by a name of that Group: so it stands there
            return [{"op": "make", "key": "tried:" + step["other"].lower(), "in": to, "body": {"kind": "Group" if act == "make" else "Note", "name": step["other"]}}]
        if act == "edit":
            [(rev,)] = self.here.owner.execute("SELECT rev FROM node WHERE id = %s", (what,)).fetchall()
            return [{"op": "edit", "id": what, "rev": rev, "change": {"fields": {"name": "written anew %d" % self.done}}}]
        raise ValueError("no way is known to do %s" % act)


if __name__ == "__main__": sys.exit(main())
