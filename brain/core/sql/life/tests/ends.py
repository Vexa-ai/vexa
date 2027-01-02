"""The story of ends.txt: how a Node ends and comes back. It runs on core/sql up to reading: which Groups end with a person is found by where each Node is found (reading/holders.sql)."""
import json
import pathlib

from shared.stand import people
from shared.stand.database import play

OWNED_BY, LIES_IN, LIMIT = 6, 7, {"nothing": 11, "see": 12, "change": 13}
ALL, WORKER = "00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"
END = "SELECT core_end_node(node => %s, why => 'over')"


class Story:
    """the names of the story and their ids; everything is done by whoever stands at the front of the line"""

    def __init__(self, database):
        self.database = database
        self.ids = {name: account["id"] for name, account in people.accounts().items()}
        self.ids.update({"all": ALL, "the worker": WORKER})

    def ask(self, who, sql, *values):
        name, _, way = who.partition(", by ")
        with self.database.as_caller(self.ids[name], through="worker" if who == "the worker" else way or "browser") as write:
            row = write.execute(sql, values).fetchone()
        return row[0] if row else None

    def link(self, who, source, target, kind):
        with self.database.as_caller(self.ids[who], fresh=True) as write:
            write.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (self.ids[source], self.ids[target], kind))
        return "yes"

    def lets(self, _, whom, right, name):
        self.database.lets(self.ids[whom], right, self.ids[name])
        return "yes"

    def writes(self, who, name, kind="Note", beside=None):
        self.ids[name] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s, beside => %s)", json.dumps({"kind": kind, "name": name}), self.ids[beside] if beside else None)
        return "yes"

    def is_asked(self, who, name, until):
        """as the API keeps a question: under the name of its request, in the person's own names"""
        self.ids[name] = self.ask(who, "SELECT id FROM core_make_at(%s, %s)", "yes:" + name, json.dumps({"kind": "Waiting", "request": name, "until": until}))
        return "yes"

    def writes_many(self, who, many, owner):
        for n in range(int(many)):
            self.writes(who, "%s%d" % (owner, n))
            self.link(who, "%s%d" % (owner, n), owner, OWNED_BY)
        return "yes"

    def live(self, who, owner):
        return str(self.database.owner.execute("SELECT count(*) FROM link l JOIN node n ON n.id = l.src WHERE l.kind = 6 AND l.dst = %s AND n.ended IS NULL", (self.ids[owner],)).fetchone()[0])

    def who_ended(self, who, name):
        row = self.database.owner.execute("SELECT f.by FROM node n JOIN fact f ON f.node = n.id AND f.id = n.ended WHERE n.id = %s", (self.ids[name],)).fetchone()
        return next(name for name, id in self.ids.items() if str(id) == str(row[0])) if row else "nobody"

    def ends(self, who, name):
        return "yes" if self.ask(who, END, self.ids[name]) else "it was so already"

    def asks_in(self, who, whom, right, group):
        with self.database.as_caller(self.ids[who], fresh=True) as write: write.execute('SELECT core_invite("group" => %s, who => %s, gives => %s)', (self.ids[group], str(self.ids[whom]), right))
        return "yes" if self.ask(whom, 'SELECT core_accept("group" => %s)', self.ids[group]) else "no"

    def ends_link(self, who, source, target, kind):
        with self.database.as_caller(self.ids[who], fresh=True) as write: return "yes" if write.execute("SELECT core_end_link(%s, %s, %s)", (self.ids[source], self.ids[target], kind)).fetchone()[0] else "no"

    def lifts(self, who, to, whom, group): return self.ends_link(who, whom, group, LIMIT[to])

    def moves(self, who, name, into):
        """no door of the API does it yet: the owner of the database, in this name, and the guards judge it as theirs"""
        with self.database.owner.transaction():
            self.database.owner.execute("SELECT core_act_as(account => %s, through => 'browser')", (self.ids[who],))
            self.database.owner.execute("UPDATE node SET stands = %s WHERE id = %s", (self.ids[into], self.ids[name]))
        return "yes"

    def account_back(self, _, person, group):
        """no door does it: the owner of the database undoes both ends"""
        with self.database.owner.transaction():
            self.database.owner.execute("SELECT core_act_as(account => %s, through => 'worker')", (WORKER,))
            for name in (person, group): self.database.owner.execute("SELECT core_unend_do(n.id, 'needed', n.ended) FROM node n WHERE n.id = %s", (self.ids[name],))
        return "yes"

    def keeps_a_day(self, who, group):
        with self.database.owner.transaction():
            self.database.owner.execute("SELECT core_act_as(account => %s, through => 'browser')", (self.ids[who],))
            self.database.owner.execute("UPDATE link SET until = now() + interval '1 day' WHERE src = %s AND dst = %s AND kind = 4", (self.ids[who], self.ids[group]))
        return "yes"

    def may_keep(self, who, group):
        with self.database.as_caller(self.ids[who], fresh=True) as write: return "yes" if write.execute("SELECT core_may('decide', %s)", (self.ids[group],)).fetchone()[0] == "yes" else "no"

    def takes_out(self, who, whom, group):
        with self.database.as_caller(self.ids[who], fresh=True) as write: write.execute("SELECT core_end_link(src, dst, kind) FROM link WHERE src = %s AND dst = %s", (self.ids[whom], self.ids[group]))
        return "yes"

    def ends_account(self, who, person=None, *names):
        """names: an heir, and the Groups they keep from now on, and the same once more"""
        with self.database.as_caller(self.ids[who], fresh=True) as write:
            [(said,)] = write.execute("SELECT core_end_account(%s, %s)", (self.ids[person or who], json.dumps({str(self.ids[group]): str(self.ids[heir]) for heir, groups in zip(names[::2], names[1::2]) if heir for group in groups.split(", ")}))).fetchall()
        return "yes" if said else "it was so already"

    def could_take_over(self, who, person):
        with self.database.as_caller(self.ids[who], fresh=True) as write: rows = write.execute("SELECT group_name, account_name FROM core_may_take_over(%s)", (self.ids[person],)).fetchall()
        return "; ".join(sorted("%s: %s" % (group, one) for group, one in rows)) or "nothing"

    def could_name(self, who, person):
        """by their ids: to anybody but the person themselves no name is told"""
        names = {str(id): name for name, id in self.ids.items()}
        with self.database.as_caller(self.ids[who], fresh=True) as write: rows = write.execute('SELECT "group"::text, account::text FROM core_may_take_over(%s)', (self.ids[person],)).fetchall()
        return "; ".join(sorted("%s: %s" % (names[group], names.get(one, "nobody")) for group, one in rows if group in names)) or "nothing"

    def keeps_by(self, _, by, group):
        with self.database._by_itself() as write: write.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 4)", (self.ids[by], self.ids[group]))
        return "yes"

    def nobody_kept(self, _, groups):
        """as the move finds it in a Brain that asked nobody: past every guard"""
        with self.database.owner.transaction():
            self.database.owner.execute("SET LOCAL session_replication_role = replica")
            for group in groups.split(", "): self.database.owner.execute("UPDATE link SET kind = 3 WHERE dst = %s AND kind = 4", (self.ids[group],))
        return "yes"

    def held_back(self, _, whom, group):
        """as an older Brain may have it: past every guard"""
        with self.database.owner.transaction():
            self.database.owner.execute("SET LOCAL session_replication_role = replica")
            self.database.owner.execute("INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, %s, %s)", (self.ids[whom], self.ids[group], LIMIT["see"], self.ids[whom]))
        return "yes"

    def stood(self, _, name, group):
        """as an older Brain may have it: past every guard"""
        with self.database.owner.transaction():
            self.database.owner.execute("SET LOCAL session_replication_role = replica")
            self.database.owner.execute("UPDATE node SET stands = %s WHERE id = %s", (self.ids[group], self.ids[name]))
        return "yes"

    def makes_many(self, who, many, called):
        for deep in range(1, int(many) + 1): self.writes(who, f"{called}{deep}", "Group", *([f"{called}{deep - 1}"] if deep > 1 else []))
        return "yes"

    def end_together(self, who, other, name):
        did = self.database.together([lambda w=w: self.ends(w, name) for w in (who, other)])
        return "one of them" if sorted(map(str, did)) == ["it was so already", "yes"] else str(did)

    def inside(self, sql):
        """an inside door: health/upkeep.sql calls it in the Worker's name, so here the owner of the database does"""
        with self.database.owner.transaction():
            self.database.owner.execute("SELECT core_act_as(account => %s, through => 'worker')", (WORKER,))
            return str(self.database.owner.execute(sql).fetchone()[0])

    def looks(self, who, name):
        """from the row itself, for this folder stands below every way to read; access says whether they see it"""
        if not self.ask(who, "SELECT true FROM core_access(ARRAY[%s::uuid])", self.ids[name]): return "not there"
        ended = self.database.owner.execute("SELECT ended FROM node WHERE id = %s", (self.ids[name],)).fetchone()[0]
        return "it lives" if ended is None else "it has ended"

    def counts_ends(self, who, name):
        return str(self.database.owner.execute("SELECT count(*) FROM fact WHERE node = %s AND body->>'op' = 'node.end'", (self.ids[name],)).fetchone()[0])


VERBS = {
    r"writes (\w+)": Story.writes,
    r"makes the Group (\w+)": lambda s, who, name: s.writes(who, name, "Group"),
    r"makes the Group (\w+) in (\w+)": lambda s, who, name, group: s.writes(who, name, "Group", group),
    r"makes the Group (\w+) in (\w+), and closes it": lambda s, who, name, group: s.writes(who, name, "Group", group) and s.ask(who, "SELECT 'yes' FROM core_close_group(%s, true)", s.ids[name]),
    r"closes (\w+)": lambda s, who, name: s.ask(who, "SELECT 'yes' FROM core_close_group(%s, true)", s.ids[name]),
    r"writes (\w+) in (\w+)": lambda s, who, name, group: s.writes(who, name, beside=group),
    r"shares (\w+) with (\w+)": lambda s, who, name, group: s.link(who, name, group, LIES_IN),
    r"asks (\w+) to (see|change|keep) in (\w+), and they come": Story.asks_in,
    r"limits (\w+) in (\w+) to (nothing|see|change)": lambda s, who, whom, group, to: s.link(who, whom, group, LIMIT[to]),
    r"ends the limit to (nothing|see|change) of (\w+) in (\w+)": Story.lifts,
    r"ends the Right to keep of (\w+) in (\w+)": lambda s, who, whom, group: s.ends_link(who, whom, group, 4),
    r"gives (\w+) to (change|keep) in (\w+)": lambda s, who, whom, right, group: s.link(who, whom, group, {"change": 3, "keep": 4}[right]),
    r"moves (\w+) into (\w+)": Story.moves,
    r"may keep (\w+)": Story.may_keep,
    r"asks how much stayed of (\w+)": lambda s, who, name: str(s.ask(who, "SELECT core_stayed(%s)", s.ids[name])),
    r"takes (\w+) out of (\w+)": Story.takes_out,
    r"ends their own Account(?:, and (\w+) keeps ([\w, ]+) from now on)?": lambda s, who, heir, groups: s.ends_account(who, None, heir, groups),
    r"ends the Account of (\w+)(?:, and (\w+) keeps ([\w, ]+?)(?:, and (\w+) keeps (\w+))? from now on)?": Story.ends_account,
    r"asks whom they can name for (\w+)": Story.could_name,
    r"keeps (\w+) for a day more": Story.keeps_a_day,
    r"leaves (\w+)": lambda s, who, group: s.ends_link(who, who, group, 4),
    r"asks who could keep what (\w+) keeps": Story.could_take_over,
    r"lets (\w+) keep in (\w+)": Story.keeps_by,
    r"knew no Keeper of (.+)": Story.nobody_kept,
    r"held (\w+) back in (\w+)": Story.held_back,
    r"stood (\w+) in (\w+)": Story.stood,
    r"makes (\d+) Groups one in the other, called (\w+)": Story.makes_many,
    r"is asked (\w+) until (\S+)": Story.is_asked,
    r"ends what is late": lambda s, who: s.inside("SELECT core_end_late(10)"),
    r"lets (\w+) (see|change) (\w+)": Story.lets,
    r"writes (\d+) that belong to (\w+)": Story.writes_many,
    r"counts what lives of (\w+)": Story.live,
    r"looks who ended (\w+)": Story.who_ended,
    r"ends (.+)": Story.ends,
    r"brings the Account of (\w+) back, and (\w+)": Story.account_back,
    r"brings (.+) back": lambda s, who, name: "yes" if s.ask(who, "SELECT core_bring_back(%s, 'needed')", s.ids[name]) else "it was so already",
    r"and (\w+) end (\w+) at the same moment": Story.end_together,
    r"looks whether (.+) has ended": Story.looks,
    r"looks whether they see (.+)": lambda s, who, name: "yes" if s.ask(who, "SELECT core_may_see(%s)", s.ids[name]) else "no",
    r"counts the ends of (\w+)": Story.counts_ends,
    r"ties (\w+) to its owner (\w+)": lambda s, who, name, owner: s.link(who, name, owner, OWNED_BY),
    # of all that belong to another: which of them the news names is found in a folder after this one (work/owned.sql)
    r"carries the ends on": lambda s, who: s.inside("SELECT core_end_owned(ARRAY(SELECT src FROM link WHERE kind = 6), 1000)"),
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="reading"))
