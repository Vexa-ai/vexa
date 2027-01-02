"""What each person sees and changes is what a plain walk over the links says. The walk is written here and asks nothing of core/sql: so a mistake of the rule cannot
hide in both. Seven Nodes of each person, Groups inside Groups, open and closed, and Rights and places thrown at random, always the same ones."""
import json
import random
import time
from datetime import datetime, timedelta, timezone

from shared.stand import people
from shared.stand.database import fresh

SEE, CHANGE, KEEP, IN, LIES_IN = 2, 3, 4, 5, 7
PEOPLE = [name for name, one in people.accounts().items() if one["kind"] == "person"]
GROUPS = {"Team": ("Acme", False), "Desk": ("Team", False), "Board": ("Acme", True), "Club": ("all", False), "Heads": ("Club", True)}      # where it stands, and is it closed
SOON = timedelta(seconds=1)
ACCOUNTS = {"User", "Program", "Identity", "Account"}         # seen where they were given a Right, but for «all»


def fill(database):
    """By the Brain itself, which asks nobody: here only what is there counts, and not who may give it."""
    dice, ids = random.Random(1), {"all": people.ALL, **{name: people.id_of(name) for name in (*PEOPLE, "Acme", "Acme Sales")}}
    nodes = [_make(database, ids[name], kind) for name in PEOPLE for kind in ["Collection"] + ["Note"] * 6]
    with database.owner.transaction():
        database.owner.execute("SET LOCAL ROLE core_owner")
        database.owner.execute("SELECT core_act_as(account => %s, through => 'worker')", (people.WORKER,))
        database.owner.execute("SELECT core_begin_by_itself()")
        for name, (around, closed) in GROUPS.items():
            [(ids[name],)] = database.owner.execute("INSERT INTO node (body, stands, closed) VALUES (%s, %s, %s) RETURNING id::text",
                                                    (json.dumps({"kind": "Group", "name": name}), ids[around], closed)).fetchall()
        groups = [ids[name] for name in ("Acme", "Acme Sales", *GROUPS)]
        for who in [*(ids[name] for name in PEOPLE if name != "Eve"), *groups]:         # Eve has a Right nowhere but in her own Group and in «all»
            for group in dice.sample([one for one in groups if one != who], 2):
                lasts = dice.choice((None, None, SOON, timedelta(days=1)))
                _tie(database, who, group, dice.choice((SEE, SEE, CHANGE, KEEP)), lasts and datetime.now(timezone.utc) + lasts)
        for _ in range(40): _tie(database, dice.choice(nodes), dice.choice([*groups, people.ALL]), LIES_IN, None)
        for at, node in enumerate(nodes):
            if at % 7: _tie(database, node, nodes[at - at % 7 - 7], IN, None)           # in the Collection of somebody else, which gives no Right
    time.sleep(SOON.total_seconds() + 0.1)


def _make(database, who, kind):
    with database.as_caller(who) as write:
        [(id,)] = write.execute("SELECT id FROM core_make_at(NULL, %s)", (json.dumps({"kind": kind}),)).fetchall()
        write.execute("INSERT INTO fact (node, source, body) VALUES (%s, 'made-up', '{\"kind\": \"note\"}')", (id,))
    return str(id)


def _tie(database, src, dst, kind, until):
    database.owner.execute("INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING", (src, dst, kind, until))


class Walk:
    """All links and places, and what follows from them. There are no limits here: must_never.py has those."""

    def __init__(self, owner):
        self.links = owner.execute("SELECT src::text, dst::text, kind, until IS NULL OR until > now() FROM link").fetchall()
        self.nodes = {id: (kind, stands, closed) for id, kind, stands, closed in owner.execute("SELECT id::text, kind, stands::text, closed FROM node").fetchall()}

    def given(self, who):
        """-> {Group: the most this one was given there, by itself or by a Group it is in}"""
        found = {people.ALL: SEE} if self.nodes[who][0] == "User" else {}
        look = [who, *found]
        while look:
            at = look.pop()
            for src, dst, kind, lives in self.links:
                if src == at and lives and SEE <= kind <= KEEP and kind > found.get(dst, 0):
                    found[dst] = kind
                    look.append(dst)
        return found

    def of(self, who):
        """-> what this one sees, what they change, and the links they read"""
        given = self.given(who) if who else {}

        def here(group):                        # out to the first closed one
            most = given.get(group, 0)
            _, around, closed = self.nodes[group]
            return max(most, here(around)) if around and not closed else most

        def on(node):
            kind, stands, closed = self.nodes[node]
            most = max((here(group) for group in [stands, *(dst for src, dst, one, _ in self.links if src == node and one == LIES_IN)] if group), default=0) if stands else 0
            if kind in ACCOUNTS: return most or (SEE if any(here(dst) for src, dst, one, lives in self.links if src == node and lives and SEE <= one <= KEEP and dst != people.ALL) else 0)
            if kind != "Group": return most
            return KEEP if here(node) == KEEP else SEE if here(node) or most and not closed else 0        # in itself, and around it unless it is closed

        has = {node: on(node) for node in self.nodes}
        sees, changes = ({node for node, most in has.items() if most >= least} for least in (SEE, CHANGE))
        links = {(src, dst, kind) for src, dst, kind, _ in self.links if who and (
            {src, dst} <= sees or SEE <= kind <= KEEP and src == who or kind in (SEE, CHANGE, KEEP, LIES_IN) and here(dst) == KEEP)}
        return sees, changes, links


def answers(database, who):
    """The same from the Brain: by the door, and by statements that ask nothing about Rights"""
    said = {"account": who} if who else {"account": None, "through": "nobody"}
    with database.as_caller(**said) as read:
        door = read.execute("SELECT id::text, may_change FROM core_access(ARRAY(SELECT x::uuid FROM unnest(%s::text[]) x))",
                            ([id for id, in database.owner.execute("SELECT id::text FROM node").fetchall()],)).fetchall()
        return {"the door: sees": {id for id, _ in door}, "the door: changes": {id for id, may in door if may},
                "the Nodes": {id for id, in read.execute("SELECT id::text FROM node").fetchall()},
                "the Facts": {id for id, in read.execute("SELECT node::text FROM fact WHERE source = 'made-up'").fetchall()},
                "the links": set(read.execute("SELECT src::text, dst::text, kind FROM link").fetchall())}


def main():
    database, wrong = fresh("who_sees", up_to="access"), 0
    fill(database)
    walk = Walk(database.owner)
    has_facts = {id for id, in database.owner.execute("SELECT node::text FROM fact WHERE source = 'made-up'").fetchall()}
    for name in [*PEOPLE, None]:
        sees, changes, links = walk.of(name and people.id_of(name))
        must = {"the door: sees": sees, "the door: changes": changes, "the Nodes": sees, "the Facts": sees & has_facts, "the links": links}
        for what, came in answers(database, name and people.id_of(name)).items():
            if came == must[what]: continue
            wrong += 1
            print("%s, %s: too much %s, too little %s" % (name or "nobody", what, sorted(came - must[what])[:5], sorted(must[what] - came)[:5]))
    return wrong


if __name__ == "__main__":
    raise SystemExit(main())
