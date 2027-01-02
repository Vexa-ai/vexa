"""The story of erase.txt: what goes with a person, what stays, and that nobody else can bring it about. It runs on core/sql up to erase."""
import json
import pathlib

from shared.stand import nodes, people
from shared.stand.database import play

IN, LIES_IN = 5, 7
WORKER = "00000000-0000-0000-0000-000000000002"
WAY = {"kind": "ours", "service": "made-up", "issuer": "https://id.example.test", "subject": "1", "address": "anna@example.test", "domain": None, "brought": False}
GIVEN = {"groups": "all", "connections": [], "right": "change"}

# Every row that still names the person, but for their empty Node, their Right on it, what the Brain says of the erase, and what they changed on others' Nodes.
LEFT = """SELECT concat_ws(', ',
    (SELECT 'a text' FROM node n WHERE n.id = %(me)s AND n.body <> '{"kind": "Erased"}'),
    (SELECT 'links' FROM link l WHERE %(me)s IN (l.src, l.dst) AND l.src <> l.dst LIMIT 1),
    (SELECT 'Facts on it' FROM fact f WHERE f.node = %(me)s AND f.body->>'op' NOT IN ('node.end', 'erase.done') LIMIT 1),
    (SELECT 'what they said' FROM fact f WHERE f.by = %(me)s AND f.node <> %(me)s AND f.source <> 'core' LIMIT 1),
    (SELECT 'answers' FROM done d WHERE d.account = %(me)s LIMIT 1),
    (SELECT 'sessions' FROM session s WHERE s.account = %(me)s LIMIT 1),
    (SELECT 'a limit' FROM fact f WHERE f.source = 'setting' AND f.body->>'for' = %(me)s::text LIMIT 1),
    (SELECT 'counts' FROM usage u WHERE u.node = %(me)s LIMIT 1),
    (SELECT 'places' FROM cursor c WHERE %(me)s IN (c.reader, c.source, c.node) LIMIT 1),
    (SELECT 'notes' FROM mark LIMIT 1))"""


class Story:
    """`Anna, just signed in` is she in the browser, a moment after she signed in; `the day of Anna` is the Brain, on that day, for her;
    Planner and Writer are programs that she let in."""

    def __init__(self, database):
        self.database, self.programs = database, set()
        self.ids = {name: one["id"] for name, one in {**people.accounts(), **nodes.nodes()}.items()}

    def ask(self, who, sql, *values):
        name = who.removeprefix("the day of ").removesuffix(", just signed in")
        said = {"through": "erase"} if who.startswith("the day of ") else {"through": "worker"} if who == "the Worker" else \
            {"through": "program", "acts_for": self.ids["Anna"]} if who in self.programs else {"fresh": who != name}
        with self.database.as_caller(WORKER if who == "the Worker" else self.ids[name], **said) as write:
            done = write.execute(sql, values)
            return done.fetchall() if done.description else []

    def look(self, sql, *values): return self.database.owner.execute(sql, *values).fetchone()[0]

    def writes(self, who, name, kind="Note", key=None, group=None):
        [(id,)] = self.ask(who, "SELECT id FROM core_make_at(%s, %s, %s)", key, json.dumps({"kind": kind, "name": name}), self.ids[group] if group else None)
        self.ids[name] = str(id)
        return "yes"

    def names(self, who, name, group):
        self.ask(who, "SELECT core_add_name(%s, %s, %s)", self.ids[name], name, self.ids[group])
        return "yes"

    def lets_in(self, who, name):
        way = "a" * 64
        with self.database.as_caller(WORKER, through="signin") as write: write.execute("SELECT core_make_person(%s, %s, %s)", (way, json.dumps(WAY), self.ids["Anna"]))
        [(self.ids[name],)] = self.ask(who, "SELECT core_let_program(%s, %s, %s, 'https://program.example.test', %s, %s)",
                                       self.ids["Anna"], "%064x" % (len(self.programs) + 1), name, json.dumps(GIVEN), way)
        self.programs.add(name)
        return "yes"

    def link(self, who, source, target, kind):
        self.ask(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", self.ids[source], self.ids[target], kind)
        return "yes"

    def lets(self, who, whom, right, group):
        """both say yes"""
        self.ask(who, "SELECT core_invite(%s, %s, gives => %s)", self.ids[group], str(self.ids[whom]), right)
        return "yes" if self.ask(whom, "SELECT core_accept(%s)", self.ids[group]) else "no"

    def makes_closed(self, who, name, group):
        """in another Group, and who keeps that does not keep this one"""
        self.writes(who, name, "Group", group=group)
        self.ask(who, "SELECT core_close_group(%s, true)", self.ids[name])
        return "yes"

    def unlink(self, who, source, target, kind):
        self.ask(who, "SELECT core_end_link(%s, %s, %s)", self.ids[source], self.ids[target], kind)
        return "yes"

    def says(self, who, name):
        self.ask(who, "INSERT INTO fact (node, source, body) VALUES (%s, 'made-up', '{\"kind\": \"note\"}')", self.ids[name])
        return "yes"

    def used(self, who):
        self.ask(who, "SELECT core_new_session()")
        self.ask(who, "SELECT core_spend('invites_a_day', 1)")
        self.ask(who, "SELECT core_save_answer('a-request-0001', repeat('0', 64), '[]')")
        return "yes"

    def limits(self, who, whom, most, key):
        """in «all», for this one alone"""
        self.ask(who, "SELECT core_set_setting(%s, %s, NULL, %s)", key, most, self.ids[whom])
        return "yes"

    def notes(self, who, name, whom, where):
        """past every guard, as the Automation of a Package would have left it: a Node that says this person, and is tied to nothing of theirs"""
        with self.database.owner.transaction():
            self.database.owner.execute("SET LOCAL session_replication_role = replica")
            if where not in self.ids: self.ids[where] = self.put({"kind": "Group", "name": where}, WORKER, people.ALL, closed=True)
            itself = self.put({"kind": "Identity", "name": "what a Package does by itself"}, WORKER, people.ALL)
            self.ids[name] = self.put({"kind": "Note", "person": self.ids[whom]}, itself, self.ids[where])
        return "yes"

    def put(self, body, owner, stands, closed=False):
        return str(self.look("INSERT INTO node (body, owner, by, stands, closed) VALUES (%s, %s, %s, %s, %s) RETURNING id", (json.dumps(body), owner, owner, stands, closed)))

    def opens(self, who, name): return "it is there" if self.ask(who, "SELECT id FROM core_access(ARRAY[%s::uuid])", self.ids[name]) else "not there"

    def changes(self, who, name):
        done = self.ask(who, "UPDATE node SET body = (body::jsonb || '{\"text\": \"other words\"}')::text, rev = rev + 1 WHERE id = %s RETURNING rev", self.ids[name])
        return "yes" if done else "no: nothing was changed"

    def end_unseen(self, who):
        """an inside door: health/upkeep.sql calls it in the Worker's name, so here the owner of the database does"""
        with self.database.owner.transaction():
            self.database.owner.execute("SELECT core_act_as(account => %s, through => 'worker')", (WORKER,))
            return str(self.look("SELECT core_end_unseen(100)"))

    def due(self, who):
        names = {id: name for name, id in self.ids.items()}
        return ", ".join(names[str(account)] for account, in self.ask(who, "SELECT account FROM core_erases_due(10)")) or "nobody"

    def day_comes(self, who, name):
        """past every guard: the usual wait is a week, and after an erase that failed a day"""
        with self.database.owner.transaction():
            self.database.owner.execute("SET LOCAL session_replication_role = replica")
            self.database.owner.execute("UPDATE fact SET body = body || jsonb_build_object('until', now()) WHERE node = %s AND body->>'op' = 'erase.asked'", (self.ids[name],))
            self.database.owner.execute("UPDATE fact SET at = at - interval '1 day' WHERE node = %s AND body->>'op' = 'erase.opened'", (self.ids[name],))
        return "yes"

    def looks_for(self, who, name): return "there" if self.look("SELECT EXISTS (SELECT 1 FROM node WHERE id = %s)", (self.ids[name],)) else "gone"

    def cut_off(self, who):
        """the last piece is written half and then lost, as when the machine goes"""
        while self.looks_for(who, "Diary") == "there": self.piece(who, 1)
        with self.database.as_caller(self.ids["Anna"], through="erase") as write:
            write.execute("SAVEPOINT cut")
            write.execute("SELECT core_erase_piece(100)")
            write.execute("ROLLBACK TO cut")
        return "yes"

    def erases_words(self, who):
        turns = 1
        while self.ask(who, "SELECT core_erase_words(2)")[0][0]: turns += 1
        return "yes" if turns > 1 else "in one"

    def piece(self, who, most): return self.ask(who, "SELECT core_erase_piece(%s)", int(most))[0][0]

    def pieces(self, who, most):
        while self.piece(who, most): pass
        return "yes"

    def begins(self, who):
        self.there = self.look("SELECT count(*) FROM node")
        self.ask(who, "SELECT core_erase_begin()")
        return "yes"

    def how_much(self, who, name):
        said, gone = self.look("SELECT (body->>'nodes')::int FROM fact WHERE node = %s AND body->>'op' = 'erase.done'", (self.ids[name],)), self.there - self.look("SELECT count(*) FROM node")
        return "as many as are gone" if said == gone else "%s, and %s are gone" % (said, gone)


VERBS = {
    r"writes (\w+)": Story.writes,
    r"writes (\w+) under a name": lambda s, who, name: s.writes(who, name, key="note:the-same"),
    r"writes (\w+) in the names of (\w+)": lambda s, who, name, group: s.writes(who, name, key=name, group=group),
    r"names (\w+) among those of (\w+)": Story.names,
    r"makes the closed Group (\w+) in (\w+)": Story.makes_closed,
    r"makes the open Group (\w+) in (\w+)": lambda s, who, name, group: s.writes(who, name, "Group", group=group),
    r"makes the Group (\w+)": lambda s, who, name: s.writes(who, name, "Group"),
    r"writes (\w+) in (\w+)": lambda s, who, name, group: s.writes(who, name, group=group),
    r"lets in (\w+)": Story.lets_in,
    r"makes the collection (\w+)": lambda s, who, name: s.writes(who, name, "Collection"),
    r"puts (\w+) into (\w+)": lambda s, who, name, into: s.link(who, name, into, IN),
    r"lets (\w+) (see|change|keep) in ([\w ]+)": Story.lets,
    r"shares (\w+) with (\w+)": lambda s, who, name, group: s.link(who, name, group, LIES_IN),
    r"takes (\w+) out of (\w+)": lambda s, who, name, group: s.unlink(who, name, group, LIES_IN),
    r"ends (\w+)": lambda s, who, name: "yes" if s.ask(who, "SELECT core_end_node(%s, 'over')", s.ids[name]) else "no",
    r"brings (\w+) back": lambda s, who, name: "yes" if s.ask(who, "SELECT core_bring_back(%s, 'needed')", s.ids[name]) else "no",
    r"is told which Groups go": lambda s, who: ", ".join(sorted(name for name, in s.ask(who, "SELECT name FROM core_groups_going()"))) or "nothing",
    r"takes out what nobody sees": Story.end_unseen,
    r"says something about (\w+)": Story.says,
    r"has a session, and used some of a limit": Story.used,
    r"limits (\w+) to (\d+) of (\w+)": Story.limits,
    r"limits (\w+) in (\w+) to (nothing|see)": lambda s, who, whom, group, to: s.link(who, whom, group, {"nothing": 11, "see": 12}[to]),
    r"ends the limit to (nothing|see) of (\w+) in (\w+)": lambda s, who, to, whom, group: s.unlink(who, whom, group, {"nothing": 11, "see": 12}[to]),
    r"gives (\w+) to keep in (\w+)": lambda s, who, whom, group: s.link(who, whom, group, 4),
    r"leaves (\w+)": lambda s, who, group: s.unlink(who, who, group, 4),
    r"takes from (\w+) to change in (\w+)": lambda s, who, whom, group: s.unlink(who, whom, group, 3),
    r"opens her Account again": lambda s, who: "yes" if s.ask(who, "SELECT core_stop_first(false)") else "no",
    r"notes (\w+) about (\w+) in (\w+)": Story.notes,
    r"opens (\w+)": Story.opens,
    r"changes (\w+)": Story.changes,
    r"keeps (\w+)": lambda s, who, name: "yes" if s.ask(who, "SELECT core_may('decide', %s) = 'yes'", s.ids[name])[0][0] else "no",
    r"asks (\w+) to keep the Brain too": lambda s, who, whom: "yes" if s.ask(who, "SELECT core_invite(\"group\" => %s, who => %s, gives => 'keep')", people.ALL, s.ids[whom]) else "no",
    r"says yes to it": lambda s, who: "yes" if s.ask(who, 'SELECT core_accept("group" => %s)', people.ALL) else "no",
    r"keeps the Brain alone again": lambda s, who: "yes" if s.ask(who, "SELECT true WHERE core_end_link(%s, %s, 4)", s.ids["Boris"], people.ALL) else "no",
    r"asks to be erased, and (\w+) keeps (\w+) from now on": lambda s, who, heir, group: "yes" if s.ask(who, "SELECT core_ask_erase(%s)", json.dumps({str(s.ids[group]): str(s.ids[heir])})) else "no",
    r"asks to be erased": lambda s, who: "yes" if s.ask(who, "SELECT core_ask_erase()") else "no",
    r"asks how it stands": lambda s, who: s.ask(who, "SELECT state FROM core_erase_of()")[0][0],
    r"takes it back": lambda s, who: "yes" if s.ask(who, "SELECT core_take_erase_back()") else "no",
    r"asks who is due": Story.due,
    r"brings the day of (\w+)": Story.day_comes,
    r"stops her Account": lambda s, who: "yes" if s.ask(who, "SELECT core_stop_first(true)") else "no",
    r"begins": Story.begins,
    r"erases what she said": Story.erases_words,
    r"takes a piece of (\d+)": lambda s, who, most: "there is more" if s.piece(who, most) else "nothing went",
    r"takes pieces of 1 until one is cut off": Story.cut_off,
    r"takes pieces of (\d+) until nothing more goes": Story.pieces,
    r"asks (\w+) into (\w+)": lambda s, who, whom, group: "yes" if s.ask(who, "SELECT core_invite(%s, %s)", s.ids[group], str(s.ids[whom])) else "no",
    r"says yes to (?!it)(\w+)": lambda s, who, group: "yes" if s.ask(who, "SELECT core_accept(%s)", s.ids[group]) else "no",
    r"asks how much went with (\w+)": Story.how_much,
    r"looks what is left of the name of (\w+)": lambda s, who, name: s.look(
        "SELECT coalesce(string_agg(x, '; '), 'nothing') FROM (SELECT body AS x FROM node WHERE id = %(me)s UNION ALL SELECT before FROM fact WHERE node = %(me)s) t WHERE x LIKE '%%' || %(name)s || '%%'",
        {"me": s.ids[name], "name": name}),
    r"erases her": lambda s, who: "yes" if s.ask(who, "SELECT core_erase_self()") else "no",
    r"looks for what is left of (\w+)": lambda s, who, name: s.look(LEFT, {"me": s.ids[name]}) or "an empty Node",
    r"looks for (\w+)": Story.looks_for,
    r"counts the names in (\w+)": lambda s, who, group: s.look("SELECT count(*) FROM fact WHERE source = 'core' AND body ? 'key' AND body->>'within' = %s", (s.ids[group],)),
    r"counts what (\w+) said on (\w+)": lambda s, who, by, name: s.look("SELECT count(*) FROM fact WHERE node = %s AND by = %s AND source <> 'core'", (s.ids[name], s.ids[by])),
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="erase"))
