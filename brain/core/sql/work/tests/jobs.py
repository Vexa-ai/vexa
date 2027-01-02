"""The story of jobs.txt: who may take a job, who has it, and where it works. It runs on core/sql up to work. One file, longer than most: one story, in which each line rests on those before it."""
import json
import pathlib
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from shared import postgres
from shared.stand import people
from shared.stand.database import play

CHANGE, IN, LIES_IN, OF_A_PACKAGE, INSTALLED = 3, 5, 7, 100, 110
KINDS = json.dumps([{"kind": "Work", "title": "title"}])
OFFERED = [{"model": ["a-model"]}]
PAID = json.dumps([{"kind": "Work", "title": "title", "needs": OFFERED, "beforehand": {"kind": "Choice", "needs": OFFERED}}])     # as the agent beside the core asks
THE_BRAIN = json.dumps([{"kind": "Work", "title": "title", "needs": [{"title": True}, {"model": ["a-model"]}],
                         "beforehand": {"kind": "Choice", "needs": [{"title": True}, {"model": ["a-model"]}], "brain": {"agreed": ["1"]}}}])     # and as it does while the Brain can pay
WORK = {"kind": "Work", "waits": {"field": "stage", "value": "waiting", "ends": ["done"]}, "asked": {"field": "asked", "kind": "WorkAsked"},
        "said": {"kind": "WorkSaid", "asked": "asked", "allowed": "allowed", "needed": "needs"}, "title": "title", "most_cents": "most_cents"}
WAY = {"kind": "ours", "service": "made-up", "issuer": "https://id.example.test", "subject": "1", "address": "carl@example.test", "domain": None, "brought": False}
ENDS = {"field": "stage", "values": ["done"]}
WAITS = "SELECT node, rev, title, account, asked FROM core_waiting_jobs(%s, %s, 10)"


def taken(no):
    if no.sqlstate != "55P03": raise no
    return "taken"


class Story:
    """Who does it is a person; `helper-1 for Anna`, an agent with the key of a job of Anna's; `Anna, in chat-1`, an agent in Anna's browser, also in the session that
    helper-6 had; `an agent`, the Brain's own, that only waits; a program; `an Automation of Watch`, and `an Automation of Watch for Eve` by her Grant."""

    def __init__(self, database):
        self.database, self.sessions, self.programs, self.texts, self.cost, self.asked, self.works_in = database, {}, {}, 0, None, {}, None
        self.ids = {name: account["id"] for name, account in people.accounts().items()}
        self.database.installs_work(WORK)

    def as_who(self, who):
        """-> what is said to core_act_as"""
        if who == "an agent": return {"account": None, "through": "agent"}
        run = re.fullmatch(r"an Automation of (\w+)(?: for (\w+))?", who)
        if run: return {"account": self.ids["Automation of " + run[1]], "through": "automation", "automation": json.dumps({"automation": people.WORKER, "rev": 1, "item": "1", "depth": 1}),
                        **({"acts_for": self.ids[run[2]], "by_grant": self.ids["Grant of " + run[2]]} if run[2] else {"at_group": self.works_in})}
        if who in self.programs: return {"account": self.ids[who], "through": "program", "acts_for": self.ids[self.programs[who]]}
        helper = re.fullmatch(r"(\S+) for (\w+)", who)
        if helper: return {"account": self.ids[helper[2]], "through": "job", **({"session": self.sessions[helper[1]]} if helper[1] in self.sessions else {})}
        chat = re.fullmatch(r"(\w+), in (\S+)", who)
        if chat: return {"account": self.ids[chat[1]], "through": "browser", **({"session": self.sessions[chat[2]]} if chat[2] in self.sessions else {})}
        return {"account": self.ids[who.split(",")[0]], "through": "browser", "fresh": who.endswith(", signed in again")}

    def ask(self, who, sql, *values):
        with self.database.as_caller(**self.as_who(who)) as write:
            done = write.execute(sql, values)
            return done.fetchall() if done.description else []

    # ---- people and what they write

    def writes(self, who, name, **body):
        [(id,)] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s)", json.dumps({"kind": "Note", "title": name, **body}))
        self.ids[name] = str(id)
        return "yes"

    def writes_in(self, who, name, group, **body):
        [(id,)] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s, %s)", json.dumps({"title": name, **body}), self.ids[group])
        self.ids[name] = str(id)
        return "yes"

    def writes_into(self, who, name, place):
        """made in the Group where the Collection stands, and filed, in one write, as a Tool of a Package does"""
        [(group,)] = self.database.owner.execute("SELECT stands FROM node WHERE id = %s", (self.ids[place],)).fetchall()
        with self.database.as_caller(**self.as_who(who)) as write:
            [(id,)] = write.execute("SELECT id FROM core_make_at(NULL, %s, %s)", (json.dumps({"kind": "Note", "title": name}), group)).fetchall()
            write.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (id, self.ids[place], IN))
        self.ids[name] = str(id)
        return "yes"

    def brings_one_for_each(self, _, name):
        """as an install at «all» leaves it: a Package, and in it a Collection of which every Group has its own"""
        make = lambda **body: str(self.by_itself("INSERT INTO node (body, stands) VALUES (%s, %s) RETURNING id", json.dumps(body), people.ALL)[0][0])
        self.ids[name] = make(kind="Collection", name=name, each=True)
        pack = make(kind="Setup", name="with " + name, owns=[self.ids[name]])
        for tie in [(self.ids[name], pack, IN), (people.ALL, pack, INSTALLED)]: self.by_itself("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", *tie)
        return "yes"

    def files_in_own(self, who, name, place):
        """as the API does it: made, and filed in the one that is meant, in one write -> whose that is"""
        with self.database.as_caller(**self.as_who(who)) as write:
            [(own,)] = write.execute("SELECT core_own_collection(%s)", (self.ids[place],)).fetchall()
            [(id,)] = write.execute("SELECT id FROM core_make_at(NULL, %s, NULL, core_group_of_collections(ARRAY[%s::uuid]))", (json.dumps({"kind": "Note", "title": name}), own)).fetchall()
            write.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (id, own, IN))
        self.ids[name] = str(id)
        return "in that of " + self.whose(own)

    def whose(self, own):
        """the Group it stands in; of one that somebody has for themselves, that person"""
        [(whose,)] = self.database.owner.execute("SELECT coalesce(core_whose_group(n.stands), n.stands)::text FROM node n WHERE n.id = %s", (own,)).fetchall()
        return {id: name for name, id in self.ids.items()}.get(whose, "nobody known")

    def is_let_in_twice(self, who, place):
        """what an Automation asks before it files something for a person, and another run of it before the first is written -> whose it is, for each"""
        came = []

        def asks(meanwhile):
            try:
                with self.database.as_caller(**self.as_who(who)) as write:
                    [(own,)] = write.execute("SELECT core_own_collection(%s)", (self.ids[place],)).fetchall()
                    meanwhile()
                came.append(self.whose(own))
            except postgres.Error as no: came.append("no: %s" % no.sqlstate)

        other = threading.Thread(target=asks, args=(lambda: None,))

        def begins_too():
            other.start()
            time.sleep(0.5)
        asks(begins_too)
        other.join()
        return ", ".join(came)

    # ---- what was asked for, and the job that names it

    def asks(self, who, name, group=None, stage="waiting", **asked):
        """as a Package does it: first what was asked for, and then the job, in one Group and in one write"""
        place = self.ids[group] if group else None
        with self.database.as_caller(**self.as_who(who)) as write:
            def make(**body):
                body = json.dumps({"title": name, **body})
                if place: return str(write.execute("SELECT id FROM core_make_at(NULL, %s, %s)", (body, place)).fetchone()[0])
                return str(write.execute("SELECT id FROM core_make_at(NULL, %s)", (body,)).fetchone()[0])
            self.ids["asked with " + name] = make(kind="WorkAsked", **asked)
            self.ids[name] = make(kind="Work", stage=stage, asked=self.ids["asked with " + name])
        self.asked[name] = asked
        return "yes"

    def asks_otherwise(self, who, name, **asked):
        """another Node of what was asked for, beside the job, and the job names that one"""
        [(place,)] = self.database.owner.execute("SELECT stands FROM node WHERE id = %s", (self.ids[name],)).fetchall()
        self.asked[name] = {**self.asked[name], **asked}
        [(id,)] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s, %s)", json.dumps({"kind": "WorkAsked", "title": name, **self.asked[name]}), place)
        self.ids["asked with " + name] = str(id)
        return self.names_it(who, name, name)

    def begins_it(self, who, name):
        """as an Automation does it, each step a write of its own: what the job is about is tied before it names what is asked for"""
        self.writes(who, name, kind="Work", stage="waiting")
        return "yes"

    def says_what_it_asks(self, who, name):
        [(id,)] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s)", json.dumps({"kind": "WorkAsked", "title": name}))
        self.ids["asked with " + name], self.asked[name] = str(id), {}
        return self.names_it(who, name, name)

    def names_it(self, who, name, other): return self.changes(who, name, {"asked": self.ids["asked with " + other]})

    def says_of_it(self, who, name, allowed):
        """in the Group they have for themselves, where a Node goes when nothing else is said"""
        [(id,)] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s)", json.dumps({"kind": "WorkSaid", "asked": self.ids["asked with " + name], "allowed": allowed}))
        self.ids["said of " + name] = str(id)
        return "yes"

    def ends(self, who, name): return "yes" if self.ask(who, "SELECT core_end_node(%s, 'over')", self.ids[name])[0][0] else "it had ended"

    def ends_account(self, who):
        with self.database.as_caller(self.ids[who], fresh=True) as write: write.execute("SELECT core_end_account(%s)", (self.ids[who],))
        return "yes"

    def how_it_stands(self, _, name):
        [(ended, row)] = self.database.owner.execute("SELECT n.ended IS NOT NULL, EXISTS (SELECT 1 FROM cursor c WHERE c.reader = n.id AND c.what = 'job') FROM node n WHERE n.id = %s", (self.ids[name],)).fetchall()
        return ("it has ended" if ended else "it lives") + (", and its row is there" if row else ", and has no row")

    def brings_back(self, who, name): return "yes" if self.ask(who, "SELECT core_bring_back(%s, 'again')", self.ids[name])[0][0] else "it had not ended"

    def describes_it_otherwise(self, who):
        """a Package of this Group alone brings a Kind of the same name, and does not say that its Nodes stay as they were made"""
        at = self.ids[who.removeprefix("an install at ")]
        pack, kind = [str(self.by_itself("INSERT INTO node (body, stands) VALUES (%s, %s) RETURNING id", json.dumps(body), at)[0][0])
                      for body in ({"kind": "Setup", "name": "of their own"}, {"kind": "Kind", "name": "WorkAsked", "shape": "Kind/2", "fields": {}})]
        for tie in [(kind, pack, IN), (at, pack, INSTALLED)]: self.by_itself("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", *tie)
        return "yes"

    def turns(self, _, name, cents):
        """as packages/new-form.sql writes it: the Brain by itself, and a new version"""
        self.by_itself("UPDATE node SET body = (body::jsonb || %s::jsonb)::text, rev = rev + 1 WHERE id = %s", json.dumps({"most_cents": int(cents)}), self.ids["asked with " + name])
        return "yes"

    def gives_a_grant(self, who, package):
        until = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        self.writes(who, "Grant of " + who, kind="Grant", person=self.ids[who], connection="Mail", expires=until, automation=self.ids["Automation of " + package])
        return "yes"

    # ---- a Package with an Automation, and who else stands beside it

    def by_itself(self, sql, *values):
        """as the Brain writes by itself, which no wall stops: with all that follows from it"""
        with self.database.as_caller(people.WORKER, through="worker") as write:
            write.execute("RESET SESSION AUTHORIZATION")
            write.execute("SELECT core_begin_by_itself()")
            done = write.execute(sql, values)
            return done.fetchall() if done.description else []

    def brings_a_package(self, who, name, group):
        """as an install writes: the Package, that it is installed, and its own closed Group, in which its Automation has a Right"""
        place = who.removeprefix("an install at ")
        at = people.ALL if place == "all" else self.ids[place]
        make = lambda closed=False, **body: str(self.by_itself("INSERT INTO node (body, stands, closed) VALUES (%s, %s, %s) RETURNING id", json.dumps(body), at, closed)[0][0])
        its = self.ids[group], self.ids["Automation of " + name] = make(True, kind="Group", name=group), make(kind="Identity", name=name)
        self.ids[name] = make(kind="Setup", name=name, owns=its)
        jobs = [(make(kind="Kind", name="Work"), self.ids[name], IN)] if place == "all" else []          # an Automation writes only what is described
        for tie in [(at, self.ids[name], INSTALLED), (its[1], its[0], CHANGE), *jobs]: self.by_itself("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", *tie)
        return "yes"

    def lets(self, _, whom, right, name):
        self.database.lets(self.ids[whom], right, self.ids[name])
        return "yes"

    def lets_work(self, _, whom, name):
        """in one Group, where the Automations work without a Grant: the job lies there too, with what was asked for"""
        self.works_in = self.works_in or self.database.lets(self.ids[whom], "change", self.ids[name])
        for tie in [(self.ids[whom], self.works_in, CHANGE), (self.ids[name], self.works_in, LIES_IN), (self.ids["asked with " + name], self.works_in, LIES_IN)]:
            self.by_itself("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", *tie)
        return "yes"

    def lets_no_more(self, _, name, whom):
        self.database.lets_no_more(self.ids[whom], self.ids[name])
        return "yes"

    def changes(self, who, name, *bodies):
        for body in bodies:
            try: done = self.ask(who, "UPDATE node SET body = (body::jsonb || %s::jsonb)::text, rev = rev + 1 WHERE id = %s RETURNING rev", json.dumps(body), self.ids[name])
            except postgres.Error as no: return taken(no)
            if not done: return "nothing was changed"
        return "yes"

    def other_words(self, who, name):
        self.texts += 1
        return self.changes(who, name, {"text": "words %d" % self.texts})

    def link(self, who, whom, name, kind):
        self.ask(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", self.ids[whom], self.ids[name], kind)
        return "yes"

    def unlink(self, who, whom, name, kind):
        self.ask(who, "SELECT core_end_link(%s, %s, %s)", self.ids[whom], self.ids[name], kind)
        return "yes"

    def says(self, who, name):
        self.ask(who, "INSERT INTO fact (node, source, body) VALUES (%s, 'made-up', '{\"kind\": \"note\"}')", self.ids[name])
        return "yes"

    def lets_in(self, who, name):
        """wherever they may change something, by the way in they came by"""
        with self.database.as_caller(people.WORKER, through="signin") as write: write.execute("SELECT core_make_person(%s, %s, %s)", ("a" * 64, json.dumps(WAY), self.ids[who]))
        [(id,)] = self.ask(who + ", signed in again", "SELECT core_let_program(%s, %s, %s, 'https://program.example.test', %s, %s)",
                           self.ids[who], "b" * 64, name, json.dumps({"right": "change", "groups": "all", "connections": []}), "a" * 64)
        self.ids[name], self.programs[name] = str(id), who
        return "yes"

    # ---- jobs

    def waits(self, who, name=None, kinds=KINDS):
        names = {id: name for name, id in self.ids.items()}
        return ", ".join("%s for %s" % (row[2], names[str(row[3])]) for row in self.ask(who, WAITS, kinds, self.ids[name] if name else None)) or "nothing"

    def takes(self, who, name, follows=None):
        session, in_chat = self.session_of(who), ", in " in who
        if session not in self.sessions: [(self.sessions[session],)] = self.ask(who, "SELECT core_new_session()")
        [(rev, asked)] = self.database.owner.execute(
            "SELECT n.rev, (SELECT c.value->'asked'->'fact' FROM cursor c WHERE c.reader = n.id AND c.what = 'job') FROM node n WHERE n.id = %s", (self.ids[name],)).fetchall()
        terms = {"ends": ENDS, **({} if in_chat else {"asked": asked or 0}), **({"follows": self.ids[follows]} if follows else {})}
        try: [(place, self.cost)] = self.ask(who, "SELECT place, micro_usd FROM core_take_job(%s, %s, %s, %s)", self.sessions[session], self.ids[name], rev, json.dumps(terms))
        except postgres.Error as no: return taken(no)
        return "yes, from %s" % place if place else "yes"

    def session_of(self, who): return who.split(", in ")[1] if ", in " in who else who.split(" ")[0]

    def who_has(self, who, name):
        names = {id: name for name, id in self.ids.items()}
        return names.get(str(self.ask(who, "SELECT core_job_holder(%s)", self.ids[name])[0][0]), "nobody")

    def take_together(self, who, other, name):
        came = self.database.together([lambda w=w: self.takes(w, name) for w in (who, other)])
        return "one of them" if sorted(map(str, came)) == ["taken", "yes"] else str(came)

    def of_the_job(self, who, sql, *more):
        """asked as the person, for whoever lost the job has no key any more, and what is tried is the answer about the session"""
        person = who.split(", in ")[0] if ", in " in who else who.split(" ")[2]
        try: [(said,)] = self.ask(person, sql, self.sessions[self.session_of(who)], *more)
        except postgres.Error as no: return taken(no)
        return "yes" if said else "no such session"

    def hears_an_answer(self, who, cost):
        """as connections/broker.py does: what it cost is written by the Brain, and only then it is asked whether they have the job still"""
        [(job,)] = self.database.owner.execute("SELECT job FROM session WHERE id = %s", (self.sessions[self.session_of(who)],)).fetchall()
        with self.database.as_caller(people.WORKER, through="worker") as write: write.execute("SELECT core_add_cost(%s, %s)", (job, int(cost)))
        return self.of_the_job(who, "SELECT core_ask_model(%s, true)")

    def is_silent(self, who, left="-1 second"):
        self.database.owner.execute("UPDATE session SET job_until = now() + %s::interval WHERE id = %s", (left, self.sessions[self.session_of(who)]))
        return "yes"

    def calls_anything(self, who):
        [(longer,)] = self.ask(who, "SELECT until > now() + interval '1 minute' FROM core_session_of(%s)", self.sessions[self.session_of(who)])
        return "has the job for longer" if longer else "has the job no longer than before"

    def goes_on(self, _, days, name):
        """the time of a job is moved back, past every guard"""
        self.database.owner.execute(
            "UPDATE cursor SET value = value || jsonb_build_object('began', now() - make_interval(days => %s)) WHERE reader = %s AND what = 'job'",
            (int(days), self.ids[name]))
        return "yes"

    def lets_go(self, _, name):
        """as packages/terms.sql does with the texts of a Kind that keeps few"""
        with self.database.owner.transaction():
            self.database.owner.execute("SET LOCAL session_replication_role = replica")
            self.database.owner.execute("DELETE FROM fact WHERE node = %s AND body->>'op' = 'node.edit'", (self.ids[name],))
        return "yes"


VERBS = {
    r"asks in (Acme Sales) for the job (\w+)": lambda s, who, group, name: s.asks(who, name, group),
    r"asks for the job (\w+)": Story.asks,
    r"asks for the job (\w+), which needs their word first": lambda s, who, name: s.asks(who, name, needs="may it read my mail"),
    r"asks for a job that names nothing": lambda s, who: s.writes(who, "Nothing", kind="Work", stage="waiting"),
    r"allows (\w+)": lambda s, who, name: s.says_of_it(who, name, True),
    r"forbids (\w+)": lambda s, who, name: s.says_of_it(who, name, False),
    r"has (\w+) name what was asked for with (\w+)": Story.names_it,
    r"has (\w+) name nothing": lambda s, who, name: s.changes(who, name, {"asked": ""}),
    r"makes the job (\w+), which names nothing yet": Story.begins_it,
    r"says what (\w+) asks for": Story.says_what_it_asks,
    r"writes (\d+) cents into what was asked for with (\w+)": lambda s, who, cents, name: s.changes(who, "asked with " + name, {"most_cents": int(cents)}),
    r"asks for (\w+) anew": lambda s, who, name: s.changes(who, name, {"stage": "thought over"}, {"stage": "waiting"}),
    r"keeps (\w+) for an agent of their own": lambda s, who, name: s.changes(who, name, {"stage": "for my own"}),
    r"lets the Brain do (\w+)": lambda s, who, name: s.changes(who, name, {"stage": "waiting"}),
    r"says that (\w+) is done": lambda s, who, name: s.changes(who, name, {"stage": "done"}),
    r"asks what waits": Story.waits,
    r"asks what waits that is paid for": lambda s, who: s.waits(who, kinds=PAID),
    r"asks what waits while the Brain pays": lambda s, who: s.waits(who, kinds=THE_BRAIN),
    r"agrees in (\w+) that the Brain pays": lambda s, who, name: s.changes(who, name, {"agreed": 1}),
    r"asks about (\w+)": Story.waits,
    r"asks for (\w+) with a model": lambda s, who, name: s.asks_otherwise(who, name, model="a-model"),
    r"asks for (\w+) with a model that is no longer offered": lambda s, who, name: s.asks_otherwise(who, name, model="an-older-model"),
    r"says in (\w+) which model does their jobs": lambda s, who, name: s.writes(who, name, kind="Choice", model="a-model"),
    r"says no more in (\w+) which model": lambda s, who, name: s.changes(who, name, {"model": ""}),
    r"writes other words into (\w+)": Story.other_words,
    r"says in (\w+) how it goes": lambda s, who, name: s.changes(who, name, {"said": "half of it is done"}),
    r"asks for (\w+) with (\d+) cents": lambda s, who, name, cents: s.asks_otherwise(who, name, most_cents=int(cents)),
    r"writes (\w+) into the Collection (\w+)": Story.writes_into,
    r"brings the Collection (\w+), of which every Group has its own": Story.brings_one_for_each,
    r"writes (\w+) into (People)": Story.files_in_own,
    r"is let into their own of (\w+) in two runs at once": Story.is_let_in_twice,
    r"gives a Grant to the Automation of (\w+)": Story.gives_a_grant,
    r"takes the Grant back": lambda s, who: "yes" if s.ask(who, "SELECT core_end_node(%s, 'over')", s.ids["Grant of " + who]) else "no",
    r"lets the (Automation of \w+) change (\w+) too": Story.lets_work,
    r"brings the Package (\w+), whose Automation stands in the Group (\w+)": Story.brings_a_package,
    r"keeps (\w+) for later": lambda s, who, name: s.asks(who, name, stage="later"),
    r"makes the Collection (\w+)": lambda s, who, name: s.writes(who, name, kind="Collection"),
    r"makes the Collection (\w+) in (Acme Sales)": lambda s, who, name, group: s.writes_in(who, name, group, kind="Collection"),
    r"shares (\w+) with (Acme Sales|Acme)": lambda s, who, name, group: s.link(who, name, group, LIES_IN),
    r"ties (\w+) to (\w+)": lambda s, who, name, other: s.link(who, name, other, OF_A_PACKAGE),
    r"unties (\w+) from (\w+)": lambda s, who, name, other: s.unlink(who, name, other, OF_A_PACKAGE),
    r"takes (\w+) out of (Drawer)": lambda s, who, name, place: s.unlink(who, name, place, IN),
    r"writes (\w+)": Story.writes,
    r"says something about (\w+)": Story.says,
    r"lets (\w+) (see|change) (\w+)": Story.lets,
    r"lets in (\w+)": Story.lets_in,
    r"reads (\w+)": lambda s, who, name: "yes" if s.ask(who, "SELECT id FROM core_read_nodes(ARRAY[%s::uuid], '{\"body\": true}')", s.ids[name]) else "not there",
    r"ends their own Account": Story.ends_account,
    r"looks how (\w+) stands": Story.how_it_stands,
    r"ends (\w+)": Story.ends,
    r"ends what was asked for with (\w+)": lambda s, who, name: s.ends(who, "asked with " + name),
    r"brings (\w+) back": Story.brings_back,
    r"brings back what was asked for with (\w+)": lambda s, who, name: s.brings_back(who, "asked with " + name),
    r"takes back what was said of (\w+) last": lambda s, who, name: s.ends(who, "said of " + name),
    r"brings a Kind of its own for what is asked for, which may be changed": Story.describes_it_otherwise,
    r"gives what was asked for with (\w+) a new form, with (\d+) cents": Story.turns,
    r"takes (\w+) back from (\w+)": Story.lets_no_more,
    r"takes (\w+)": Story.takes,
    r"takes (\w+), which follows (\w+)": Story.takes,
    r"and (.+) take (\w+) at the same moment": Story.take_together,
    r"is at (.+)": lambda s, who, place: s.of_the_job(who, "SELECT core_still_at_it(%s, %s)", place),
    r"hears an answer of its model for (\d+)": Story.hears_an_answer,
    r"hears what the job has cost": lambda s, who: str(s.cost),
    r"asks who has (\w+)": Story.who_has,
    r"goes on (\d+) days for (\w+)": Story.goes_on,
    r"takes out what (\w+) said before": Story.lets_go,
    r"puts it down": lambda s, who: s.of_the_job(who, "SELECT core_leave_job(%s)"),
    r"is silent for too long": Story.is_silent,
    r"has a moment left": lambda s, who: s.is_silent(who, "20 seconds"),
    r"calls anything": Story.calls_anything,
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="work"))
