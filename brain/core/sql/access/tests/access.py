"""The story of access.txt: who sees, who changes, and who may let others in. Whoever gives a Right asks first (core_may) and then writes: the two must agree.
It runs on core/sql up to work, for a Grant ends in life, and a job is taken in work.
One file, longer than most: one story, in which each line rests on those before it, and a good third is the list of its sentences."""
import hashlib
import json
import pathlib
import time
from datetime import datetime, timedelta, timezone

from shared.stand import people
from shared.stand.database import play

ACT = {2: "give", 3: "give", 4: "give", 7: "share", 11: "decide", 12: "decide", 13: "decide"}
RIGHT, IN, OWNED_BY, LIES_IN, SHOWN_IN, INSTALLED, LIMIT = {"see": 2, "change": 3, "keep": 4}, 5, 6, 7, 10, 110, {"nothing": 11, "see": 12, "change": 13}
BROKER = "00000000-0000-0000-0000-000000000003"
MOMENT = timedelta(seconds=1.5)
LOOK = "SELECT id FROM node WHERE id = %s"
TIE = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"
UNTIE = "SELECT true WHERE core_end_link(%s, %s, %s)"
SAY = "INSERT INTO fact (node, source, body) VALUES (%s, %s, %s)"
EVENT = '{"kind": "hook"}'
WORK = {"kind": "Work", "waits": {"field": "stage", "value": "waiting", "ends": ["done"]}, "asked": {"field": "asked", "kind": "WorkAsked"}}
WAY = {"kind": "ours", "service": "made-up", "issuer": "https://id.example.test", "subject": "1", "address": "anna@example.test", "domain": None, "brought": False}


class Story:
    """Who does it: a person; `Dana, signed in again`; `Anna, by asks`; `a run of Dana's`; `Anna's helper`, an agent with the key of a job of theirs;
    a program that was let in; `Watch for Anna`, the Automation of that Package by a Grant of Anna's, at work in Mill; `Anna, by a Tool of Watch`, who pressed it; `the Broker`, and `the Broker for Anna` by a Grant; `the Worker`; `the database itself`, which no wall stops."""

    def __init__(self, database):
        self.database, self.session, self.programs = database, None, set()
        self.ids = {"all": people.ALL, "the Broker": BROKER, "the Worker": people.WORKER, **{name: one["id"] for name, one in people.accounts().items()}}

    def as_who(self, who):
        """-> what is said to core_act_as"""
        name, _, how = who.partition(", ")
        if how == "signed in again": return {"account": self.ids[name], "fresh": True}
        if how.startswith("by a Tool of "): return {"account": self.ids[name], "tool": self.ids[how.removeprefix("by a Tool of ")]}
        if how.startswith("by "): return {"account": self.ids[name], "through": how[3:]}
        if who.startswith("a run of "):
            whose = self.ids[who.removeprefix("a run of ").partition("'s")[0]]
            return {"account": whose, "through": "automation", "automation": json.dumps({"automation": BROKER, "rev": 1, "item": "1", "depth": 1})}
        if who == "Anna's helper": return {"account": self.ids["Anna"], "through": "job", **({"session": self.session} if self.session else {})}
        if who == "the Broker": return {"account": BROKER, "through": "connection"}
        if who == "the Broker for Anna": return {"account": BROKER, "through": "connection", "acts_for": self.ids["Anna"], "by_grant": self.ids["the Grant"]}
        if who == "the Worker": return {"account": people.WORKER, "through": "worker"}
        if who == "Watch for Anna": return {"account": self.ids["Watch"], "through": "automation", "acts_for": self.ids["Anna"], "by_grant": self.ids["the Grant"], "at_group": self.ids["Mill"],
                                            "automation": json.dumps({"automation": BROKER, "rev": 1, "item": "1", "depth": 1})}
        if who in self.programs: return {"account": self.ids[who], "through": "program", "acts_for": self.ids["Anna"]}
        return {"account": self.ids[who]}

    def ask(self, who, sql, *values):
        """One write. -> its rows; of a statement that gives none, how many it changed"""
        if who == "the database itself": return self._came(self.database.owner.execute(sql, values))
        with self.database.as_caller(**self.as_who(who)) as write: return self._came(write.execute(sql, values))

    @staticmethod
    def _came(done): return done.fetchall() if done.description else done.rowcount

    def is_so(self, who, sql, *values):
        [(said,)] = self.ask(who, sql, *values)
        return "yes" if said else "no"

    def did(self, who, sql, *values): return "yes" if self.ask(who, sql, *values) else "nothing was changed"

    # ---- Nodes and Facts

    def writes(self, who, name, kind="Note", **more):
        [(self.ids[name],)] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s)", json.dumps({"kind": kind, "name": name, **more}))
        return "yes"

    def writes_in_names(self, who, name, group, kind="Note"):
        [(id, made)] = self.ask(who, "SELECT id, created FROM core_make_at(%s, %s, %s)", name, json.dumps({"kind": kind, "name": name}), self.ids[group])
        if made: self.ids[name] = id
        return "yes" if made else "it is there" if id == self.ids[name] else "another one is there"

    def opens(self, who, name): return "opened" if self.ask(who, LOOK, self.ids[name]) else "not there"

    def told_of(self, who, name):
        return {True: "it may be changed", False: "it is only seen"}[self.ask(who, "SELECT may_change FROM core_access(ARRAY[%s]::uuid[])", self.ids[name])[0][0]]

    def changes(self, who, name, rev="rev + 1"): return self.did(who, "UPDATE node SET body = body || ' ', rev = " + rev + " WHERE id = %s", self.ids[name])

    def made_among(self, who, name):
        [(lines,)] = self.ask(who, "SELECT facts->'lines' FROM core_read_nodes(ARRAY[%s::uuid], '{\"facts\": {\"kinds\": [\"node.create\"], \"most\": 1}}')", self.ids[name])
        within = lines[0]["body"].get("within")
        return next((name for name, id in self.ids.items() if str(id) == within), "it is not told")

    def reads(self, who, name, source): return "it is told" if self.ask(who, "SELECT id FROM fact WHERE node = %s AND source LIKE %s", self.ids[name], source) else "nothing"

    def told_when(self, who, name):
        [(ended,)] = self.ask(who, "SELECT core_right_ended(%s)", self.ids[name])
        return "it is told" if ended else "nothing"

    # ---- links

    def ties(self, who, src, kind, dst):
        act, what, to = ACT.get(kind), *((self.ids[src], self.ids[dst]) if kind == LIES_IN else (self.ids[dst], self.ids[src]))
        asked = "yes" if act is None else self.is_so(who, "SELECT core_may(%s, %s, %s) = 'yes'", act, what, None if act == "decide" else to)      # what shows is two acts
        wrote = self.did(who, TIE, self.ids[src], self.ids[dst], kind)
        return wrote if asked == "yes" else "written, though the question said no"

    def unties(self, who, src, kind, dst): return self.did(who, UNTIE, self.ids[src], self.ids[dst], kind)

    def for_a_moment(self, who, whom, right, group):
        return self.did(who, "UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = %s", datetime.now(timezone.utc) + MOMENT, self.ids[whom], self.ids[group], RIGHT[right])

    def waits(self, who):
        time.sleep(MOMENT.total_seconds() + 0.1)
        return "yes"

    def time_is_up(self, who):
        with self.database.as_caller(**self.as_who(who)) as write:
            write.execute("RESET SESSION AUTHORIZATION")          # the API may not call it: health/upkeep.sql does
            return write.execute("SELECT core_time_is_up(100)").fetchone()[0]

    def together(self, *writes):
        """Each is (who, sql, values), and all begin at one moment."""
        came = self.database.together([lambda one=one: self.ask(*one) for one in writes])
        for one in came:
            if isinstance(one, Exception) and getattr(one, "sqlstate", None) not in ("23514", "42501", "VX004"): raise one
        return ("none", "one of them", "both")[sum(not isinstance(one, Exception) for one in came)]

    # ---- an Account

    def reads_of(self, who, field, whom):
        found = self.ask(who, "SELECT body::jsonb->>%s FROM node WHERE id = %s", field, self.ids[whom])
        return found[0][0] if found and found[0][0] else "none"

    def comes_from_outside(self, who, address):
        """As the sign-in does it for somebody of whom no list and no domain of this Brain knows."""
        way = {**WAY, "subject": address, "address": address, "brought": True}
        with self.database.as_caller(people.WORKER, through="signin") as write:
            [(self.ids[who],)] = write.execute("SELECT core_make_person(%s, %s, NULL)", (hashlib.sha256(address.encode()).hexdigest(), json.dumps(way))).fetchall()
        return self.proves(who, address)

    def proves(self, who, address):
        """As the sign-in does it when a service said that the address is theirs."""
        with self.database.as_caller(people.WORKER, through="signin") as write:
            write.execute("SELECT core_came_for(%s, %s)", (address, self.ids[who]))
            write.execute("SELECT core_note_login(%s, %s)", (self.ids[who], json.dumps({"did": "address_proved", "service": "google", "address": address})))
        return "yes"

    # ---- to be asked into a Group

    def waits_for(self, who):
        return ", ".join(sorted("%s: %s %s" % line for line in self.ask(who, "SELECT name, gives, title FROM core_waits_for_me()"))) or "nothing"

    def asked_by_address(self, who, group):
        return ", ".join(sorted("%s: %s" % line for line in self.ask(who, "SELECT address, state FROM core_rights_given(NULL, 50) WHERE node = %s AND address IS NOT NULL", self.ids[group])))

    # ---- a Group closed and opened, and where they make something

    def closes(self, who, name, closed=True): return self.did(who, "SELECT core_close_group(%s, %s)", self.ids[name], closed)

    def has_for_themselves(self, who, name):
        [(self.ids[name],)] = self.ask(who, "SELECT core_group_of_their_own(%s)", self.ids[who])
        return "yes" if self.ids[name] else "no"

    def finds(self, who, key):
        [(found,)] = self.ask(who, "SELECT core_find_name(%s)", key)
        return next((name for name, id in self.ids.items() if str(id) == str(found)), "nothing" if found is None else "another one")

    def chooses_from(self, who, above):
        names = {str(id): name for name, id in self.ids.items()}
        [(groups,)] = self.ask(who, "SELECT core_my_groups(%s)", self.ids[above])
        return ", ".join(sorted(names[str(id)] for id in groups)) or "nothing"

    # ---- who acts for somebody

    def lets_in(self, who, name, given):
        with self.database.as_caller(people.WORKER, through="signin") as write: write.execute("SELECT core_make_person(%s, %s, %s)", ("a" * 64, json.dumps(WAY), self.ids[who]))
        [(self.ids[name],)] = self.ask(who + ", signed in again", "SELECT core_let_program(%s, %s, %s, 'https://program.example.test', %s, %s)",
                                       self.ids[who], hashlib.sha256(name.encode()).hexdigest(), name, json.dumps({"connections": [], **given}), "a" * 64)
        self.programs.add(name)
        return "yes"

    def begins(self, who):
        [(self.session,)] = self.ask(who, "SELECT core_new_session()")
        return "yes"

    def takes(self, who, name, group=None):
        self.database.installs_work(WORK)
        make = lambda key, **body: self.ask("Anna", "SELECT id FROM core_make_at(%s, %s, %s)", key, json.dumps(body), group and self.ids[group])[0][0]
        self.ids[name] = make(group and name, kind="Work", name=name, stage="waiting", asked=str(make(None, kind="WorkAsked", name=name)))
        [(asked,)] = self.ask("the database itself", "SELECT value->'asked'->'fact' FROM cursor WHERE reader = %s AND what = 'job'", self.ids[name])
        terms = {"asked": asked, "ends": {"field": "stage", "values": ["done"]}}
        return "yes" if self.ask(who, "SELECT until FROM core_take_job(%s, %s, 1, %s)", self.session, self.ids[name], json.dumps(terms)) else "no such session"

    def may(self, who, act, name):
        [(said,)] = self.ask(who, "SELECT core_may(%s, %s)", act, self.ids[name])
        return "yes" if said == "yes" else "no: " + said

    def puts_on(self, who, name):
        """As an install writes: the Package, the Account of its Automation, and what it says of a Kind, for an Automation writes only what is described."""
        at = self.ids[who.removeprefix("an install at ")]
        with self.database.as_caller(people.WORKER, through="worker") as write:
            write.execute("RESET SESSION AUTHORIZATION")
            write.execute("SELECT core_begin_by_itself()")
            make = lambda **body: str(write.execute("INSERT INTO node (body, stands) VALUES (%s, %s) RETURNING id", (json.dumps(body), at)).fetchone()[0])
            self.ids[name], kind = make(kind="Identity", name=name), make(kind="Kind", name="Note")
            package = make(kind="Setup", name=name, owns=[self.ids[name], kind])
            for tie in (at, package, INSTALLED), (kind, package, IN): write.execute(TIE, tie)
        return "yes"

    def gives_a_grant(self, who, name, to=None):
        return self.writes(who, "the Grant", "Grant", person=str(self.ids[who]), connection=name, **({"automation": str(self.ids[to])} if to else {}), expires=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat())

    def asks_for_grants(self, who, whose):
        [(many,)] = self.ask(who, "SELECT count(*) FROM core_living_grants(account => %s)", self.ids[whose])
        return "there is one" if many == 1 else "%d of them" % many

    def told_to(self, who, whom):
        """How much of all that is there somebody would see: of a person who has ended it is asked as if they had, and nothing of that is kept."""
        base, ended = self.database.owner, whom.removesuffix(", who has ended")
        account, everything = self.ids.get(ended), "SELECT count(*) FROM core_rights_on(%s, ARRAY(SELECT n.id FROM node n))"
        if ended == whom: return "something" if base.execute(everything, (account,)).fetchone()[0] else "nothing"
        base.execute("BEGIN")
        try:
            base.execute("SET LOCAL session_replication_role = replica")
            base.execute("UPDATE node SET ended = 1 WHERE id = %s", (account,))
            return "something" if base.execute(everything, (account,)).fetchone()[0] else "nothing"
        finally: base.execute("ROLLBACK")

    def opens_twice(self, who, name):
        """The second time in the same write, after their person ended the Grant in another."""
        with self.database.as_caller(**self.as_who(who)) as write:
            first = write.execute(LOOK, (self.ids[name],)).fetchone()
            self.ask("Anna", "SELECT core_end_grants('Mail')")
            then = write.execute(LOOK, (self.ids[name],)).fetchone()
        return "%s, and then %s" % tuple("opened" if one else "not there" for one in (first, then))


NAME = r"([A-Z]\w*(?: Sales)?|all)"
VERBS = {
    r"writes (\w+)": Story.writes,
    rf"writes (\w+) in {NAME}": Story.writes_in_names,
    r"makes the (Group|Connection|Site) (\w+)": lambda s, who, kind, name: s.writes(who, name, kind),
    rf"makes something at the name (\S+)(?: in {NAME})?": lambda s, who, key, group: s.did(who, "SELECT id FROM core_make_at(%s, %s, %s)", key, '{"kind": "Note"}', group and s.ids[group]),
    r"also calls (\w+) by the name (\S+)": lambda s, who, name, key: s.did(who, "SELECT core_add_name(%s, %s)", s.ids[name], key),
    rf"makes the Group (\w+) in {NAME}": lambda s, who, name, group: s.writes_in_names(who, name, group, "Group"),
    rf"closes {NAME}": Story.closes,
    rf"opens up {NAME}": lambda s, who, name: s.closes(who, name, False),
    r"has the Group (\w+) for themselves": Story.has_for_themselves,
    r"finds what is called (\w+)": Story.finds,
    rf"is asked to choose from in {NAME}": Story.chooses_from,
    rf"opens (?:the Group )?{NAME}": Story.opens,
    rf"is told of {NAME}": Story.told_of,
    rf"writes the Tool (\w+) in {NAME}": lambda s, who, name, group: s.writes_in_names(who, name, group, "Tool"),
    r"looks whether (\w+) counts as a Keeper's": lambda s, who, name: "a Keeper vouches for it" if s.ask(who, "SELECT node FROM core_by_keeper(ARRAY[%s::uuid], %s)", s.ids[name], people.ALL) else "nobody vouches for it",
    r"opens (\w+), and again when Anna has ended the Grant": Story.opens_twice,
    rf"changes (?:the Group )?{NAME}": Story.changes,
    r"changes (\w+) as it was at the beginning": lambda s, who, name: s.changes(who, name, "2"),
    r"brings back (\w+)": lambda s, who, name: s.did(who, "SELECT core_bring_back(%s, 'person')", s.ids[name]),
    r"ends (\w+)": lambda s, who, name: s.did(who, "SELECT core_end_node(%s, 'over')", s.ids[name]),
    rf"lets {NAME} (see|change|keep) in {NAME}": lambda s, who, whom, right, group: s.ties(who, whom, RIGHT[right], group),
    rf"lets {NAME} (see|change|keep) in {NAME} for a moment more": Story.for_a_moment,
    rf"takes from {NAME} to (see|change|keep) in {NAME}": lambda s, who, whom, right, group: s.unties(who, whom, RIGHT[right], group),
    rf"limits {NAME} in {NAME} to (\w+)": lambda s, who, whom, group, to: s.ties(who, whom, LIMIT[to], group),
    rf"ends the limit to (\w+) of {NAME} in {NAME}": lambda s, who, to, whom, group: s.unties(who, whom, LIMIT[to], group),
    rf"reads the limit of {NAME} in {NAME}": lambda s, who, whom, group: "it is told" if s.ask(
        who, "SELECT kind FROM link WHERE src = %s AND dst = %s AND kind = ANY (%s)", s.ids[whom], s.ids[group], list(LIMIT.values())) else "nothing",
    rf"shares (\w+) with {NAME}": lambda s, who, name, group: s.ties(who, name, LIES_IN, group),
    rf"takes (\w+) out of {NAME}": lambda s, who, name, group: s.unties(who, name, LIES_IN, group),
    r"reads the (name|given) of (\w+)": Story.reads_of,
    r"reads the address of (\w+)": lambda s, who, name: dict(s.ask(who, "SELECT account::text, address FROM core_addresses_of(ARRAY[%s::uuid])", s.ids[name])).get(str(s.ids[name]), "none"),
    r"comes from outside by (\S+)": Story.comes_from_outside,
    r"proves the address (\S+)": Story.proves,
    r"says as a sign-in that the address (\S+) is theirs": lambda s, who, address: s.did(
        who, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", s.ids[who], json.dumps({"did": "address_proved", "service": "google", "address": address})),
    rf"asks (\S+@\S+) into {NAME}": lambda s, who, address, group: s.did(who, 'SELECT core_invite("group" => %s, who => %s)', s.ids[group], address),
    rf"asks (\w+) to (see|change|keep) in {NAME}": lambda s, who, whom, right, group: s.did(
        who, 'SELECT core_invite("group" => %s, who => %s, gives => %s)', s.ids[group], s.ids[whom], right),
    r"asks what waits for them": Story.waits_for,
    rf"asks whom they asked into {NAME}": Story.asked_by_address,
    rf"says yes to {NAME}": lambda s, who, group: s.did(who, "SELECT core_accept(%s)", s.ids[group]),
    rf"says no to {NAME}": lambda s, who, group: s.did(who, "SELECT core_decline(%s)", s.ids[group]),
    rf"leaves {NAME}": lambda s, who, group: s.did(who, "SELECT core_leave(%s)", s.ids[group]),
    rf"and (\w+) leave {NAME} at the same moment": lambda s, who, other, group: s.together(*[(one, "SELECT core_leave(%s)", s.ids[group]) for one in (who, other)]),
    r"waits for a moment": Story.waits,
    r"ends what time has ended": Story.time_is_up,
    r"asks when their Right to (\w+) ended": Story.told_when,
    r"says something about (\w+) as (\S+)": lambda s, who, name, source: s.did(who, SAY, s.ids[name], source, '{"kind": "note"}'),
    r"says that something came to (\w+)": lambda s, who, name: s.did(who, SAY, s.ids[name], "broker:Mail", EVENT),
    r"asks how much came to (\w+)": lambda s, who, name: str(s.ask(who, "SELECT count(*) FROM fact WHERE node = %s AND body->>'kind' = 'hook'", s.ids[name])[0][0]),
    r"writes anew what was said about (\w+)": lambda s, who, name: s.did(who, "UPDATE fact SET body = '{}' WHERE node = %s", s.ids[name]),
    r"reads what the Brain says of (\w+)": lambda s, who, name: s.reads(who, name, "core"),
    r"reads among whose names (\w+) was made": Story.made_among,
    r"lets in (\w+), which only looks in all their Groups": lambda s, who, name: s.lets_in(who, name, {"right": "see", "groups": "all"}),
    rf"lets in (\w+), which only looks in {NAME}": lambda s, who, name, group: s.lets_in(who, name, {"right": "see", "groups": [str(s.ids[group])]}),
    rf"lets in (\w+), which works in {NAME}": lambda s, who, name, group: s.lets_in(who, name, {"right": "change", "groups": [str(s.ids[group])]}),
    r"begins": Story.begins,
    r"looks at all there is as (.+)": Story.told_to,
    rf"takes the job (\w+)(?: in {NAME})?": Story.takes,
    r"gives a Grant at (\w+)(?: to (\w+))?": Story.gives_a_grant,
    r"puts on the Package (\w+)": Story.puts_on,
    r"shows (\w+) in (\w+)": lambda s, who, name, site: s.ties(who, name, SHOWN_IN, site),
    r"files (\w+) in (\w+)": lambda s, who, name, into: s.did(who, TIE, s.ids[name], s.ids[into], IN),
    r"ties (\w+) to its owner (\w+)": lambda s, who, name, to: s.did(who, TIE, s.ids[name], s.ids[to], OWNED_BY),
    r"asks how many tied something of theirs to (\w+)": lambda s, who, name: str(s.ask(who, "SELECT count(*) FROM fact WHERE node = %s AND source = 'core' AND body->>'kind' = '6'", s.ids[name])[0][0]),
    r"makes the Connection (\w+) with a key in it": lambda s, who, name: s.writes(who, name, "Connection", provider="made-up"),
    r"may go out through (\w+)": lambda s, who, name: s.may(who, "see", name),
    r"may go out with the key of (\w+)": lambda s, who, name: s.may(who, "use", name),
    r"gives (\w+) a key": lambda s, who, name: s.did(who, "SELECT core_must('decide', %s)", s.ids[name]),
    r"recalls (\w+)": lambda s, who, name: s.may(who, "recall", name),
    r"reads behind (\w+)": lambda s, who, name: s.may(who, "see", name),
    r"hears (\w+)": lambda s, who, name: s.may(who, "hear", name),
    r"lets the Broker read (\w+|the Grant)": lambda s, who, name: s.did(who, "SELECT core_let_broker_read(%s)", s.ids[name]),
    r"asks for the Grants of (\w+)": Story.asks_for_grants,
    rf"keeps {NAME}": lambda s, who, group: s.is_so(who, "SELECT core_may('decide', %s) = 'yes'", s.ids[group]),
    rf"sets (\w+) at {NAME} to (\w+)": lambda s, who, key, group, value: s.did(who, "SELECT core_set_setting(%s, %s, %s)", key, value, s.ids[group]),
    rf"limits {NAME} in {NAME} to (\w+) of (\w+)": lambda s, who, whom, group, value, key: s.did(
        who, "SELECT core_set_setting(%s, %s, %s, %s)", key, value, s.ids[group], s.ids[whom]),
    rf"reads (\w+) at {NAME}": lambda s, who, key, group: "it is told" if s.ask(who, "SELECT value FROM core_settings_seen(%s) WHERE key = %s", s.ids[group], key) else "nothing",
    rf"would set (\w+) at {NAME} to (\w+)": lambda s, who, key, group, value: s.ask(
        who, "SELECT 'it waits for a yes' FROM core_setting_before(%s, %s, %s)", key, value, s.ids[group])[0][0],
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="work"))
