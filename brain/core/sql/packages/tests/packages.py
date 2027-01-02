"""The story of packages.txt: what is in force once a Package is installed, and for whom. It runs on core/sql up to packages."""
import json
import pathlib

from core.sql.packages.install.tests.install import PLACE, WHICH, WORKER, Story as Install, sent
from shared.stand.database import play


class Story(Install):
    def puts_in(self, who, name, version, changed, group):
        """a look, and what was seen goes in"""
        self.looks(who, sent(name, version, changed), group)
        return self.puts_in_what_was_seen(who)

    def tools(self, who):
        with self.database.as_caller(self.ids[who]) as write:
            rows = write.execute("SELECT t.body::jsonb->>'name', t.package_by_keeper FROM core_tools_for(%s) t ORDER BY 1", (self.ids[who],)).fetchall()
        return ", ".join(name + (" of a Keeper of all" if trusted else "") for name, trusted in rows) or "nothing"

    def sees(self, who, name): return "yes" if self.ask(who, "SELECT true FROM core_access(ARRAY[%s::uuid])", self.node_of(name)) else "no such Node"

    def why_not(self, who, group):
        with self.database.as_caller(WORKER, through="worker") as write:
            rows = write.execute("SELECT coalesce(a.why, 'it runs') FROM core_automations_at() a WHERE a.at_group = %s", (self.ids[group],)).fetchall()
        return ", ".join(why for why, in rows) or "none"

    def account_called(self, short):
        [(account,)] = self.database.owner.execute("SELECT id FROM node WHERE kind = 'Identity' AND ended IS NULL AND body::jsonb->>'name' = %s", (short,)).fetchall()
        return account

    def its_account_makes(self, who, short):
        run = json.dumps({"automation": str(self.node_of("automation:%s/ask" % short)), "rev": 1, "item": "1", "depth": 1})
        with self.database.as_caller(self.account_called(short), through="automation", automation=run, at_group=self.ids["all"]) as write:
            write.execute("SELECT core_make_at(NULL, %s, %s)", (json.dumps({"kind": "Call", "line": "what came in"}), self.ids["all"]))
        [(made,)] = self.database.owner.execute("SELECT id FROM node WHERE kind = 'Call'").fetchall()
        self.ids["what %s made" % short] = made
        return "yes"

    def lets_its_account_change(self, who, short, group):
        [(change,)] = self.database.owner.execute("SELECT core_link_of(core_right_of('change'))").fetchall()
        self.ask(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s) RETURNING true", self.account_called(short), self.ids[group], change, fresh=True)
        return "yes"

    def sees_made(self, who, short): return "yes" if self.ask(who, "SELECT true FROM core_access(ARRAY[%s::uuid])", self.ids["what %s made" % short]) else "no such Node"

    def switches_off(self, who, name):
        self.ask(who, "SELECT core_switch_automation(%s, %s, false)", self.node_of(name), self.ids["all"], fresh=True)
        return "yes"

    def narrower(self, who, one, other): return self.called(self.ask(who, "SELECT core_narrower(%s, %s)", self.ids.get(one) or self.node_of(one), self.ids.get(other) or self.node_of(other)))

    def works_in(self, who, name, begun):
        lies_in = self.ask(who, "SELECT a.lies_in FROM core_automations_at(one => %s) a", self.node_of(name))
        return self.called(self.ask(who, "SELECT core_narrower(%s, %s)", self.ids.get(begun) or self.node_of(begun), lies_in))

    def called(self, group):
        """what this story calls that Group"""
        return next((name for name in (*self.ids, "group:hounds/yard", "group:hounds/barn") if str(self.ids.get(name) or self.node_of(name)) == str(group)), "nowhere")

    def is_brought(self, who, name):
        [(there,)] = self.database.owner.execute("SELECT EXISTS (SELECT 1 FROM node WHERE id = %s AND ended IS NULL)", (self.node_of(name),)).fetchall()
        return "yes" if there else "no"

    def its_account_sees(self, who, short, name):
        account = self.account_called(short)
        [(sees,)] = self.database.owner.execute("SELECT EXISTS (SELECT 1 FROM core_rights_on(%s, ARRAY[%s::uuid]))", (account, self.node_of(name))).fetchall()
        return "yes" if sees else "no"

    def keeps(self, who, group, **said): return "yes" if self.ask(who, "SELECT core_may('decide', %s) = 'yes'", self.ids.get(group) or self.node_of(group), **said) else "no"

    def asks_in(self, who, whom, group):
        self.ask(who, "SELECT core_invite(%s, %s)", self.node_of(group), self.ids[whom])
        return "yes"

    def by_tool(self, who, tool, does, *rest):
        return does(self, who, *rest, through="machine", tool=self.node_of("tool:notes/" + tool))

    def stamps(self, who, name, **said):
        self.ask(who, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'made-up') RETURNING true", self.ids[name], json.dumps({"kind": "stamp"}), **said)
        return "yes"

    def ties(self, who, name, to, code, **said):
        self.ask(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s) RETURNING true", self.ids[name], self.ids[to], int(code), **said)
        return "yes"

    def own(self, who):
        """the Collection that the Group they work in has for itself, and whose it is"""
        shared = self.node_of("collection:notes/memos")
        with self.database.as_caller(self.ids[who]) as write:
            [(own,)] = write.execute("SELECT core_own_collection(%s)", (shared,)).fetchall()
        if str(own) == shared: return "the shared one"
        self.ids["own of " + who] = own
        [(name,)] = self.database.owner.execute("SELECT g.body::jsonb->>'name' FROM node n JOIN node g ON g.id = n.stands WHERE n.id = %s", (own,)).fetchall()
        return "that of " + name

    def makes(self, who, name, *into, names_of=None):
        """into these Collections, in one write, as the API does it. -> whose the Group is that it stands in"""
        with self.database.as_caller(self.ids[who]) as write:
            [(beside,)] = write.execute("SELECT core_group_of_collections(ARRAY(SELECT core_own_collection(c) FROM unnest(%s::uuid[]) c))", ([self.ids.get(one) or self.node_of(one) for one in into],)).fetchall()
            [(self.ids[name],)] = write.execute("SELECT id FROM core_make_at(%s, %s, %s, %s)", (
                "made:" + name if names_of else None, json.dumps({"kind": "Note", "name": name}), self.ids[names_of] if names_of else None, beside)).fetchall()
        [(group, own)] = self.database.owner.execute("SELECT g.body::jsonb->>'name', g.id = core_group_of_their_own(%s) FROM node n JOIN node g ON g.id = n.stands WHERE n.id = %s",
                                                     (self.ids[who], self.ids[name])).fetchall()
        return "their own" if own else "that of " + group

    def makes_collection(self, who, name, group):
        self.ids[name] = self.ask(who, "SELECT id FROM core_make_at(%s, %s, %s)", "list:" + name, json.dumps({"kind": "Collection", "name": name}), self.ids[group])
        return "yes"

    def sees_own_of(self, who, other):
        return "yes" if self.ask(who, "SELECT true FROM core_access(ARRAY[%s::uuid])", self.ids["own of " + other]) else "no such Node"

    def names(self, who, name, picture):
        """somebody with this picture; the second time it is another picture"""
        body = json.dumps({"kind": "Sitter", "picture": str(self.ids[picture])})
        if name not in self.ids: self.ids[name] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s)", body)
        else: self.ask(who, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s RETURNING true", body, self.ids[name])
        return "yes"

    def ends(self, who, name): return "yes" if self.ask(who, "SELECT true FROM core_end_node(node => %s, why => 'over')", self.ids[name]) else "no"

    def sets(self, who, key, value):
        self.ask(who, "SELECT core_set_setting(%s, %s::jsonb)", key, value, fresh=True)
        return "yes"

    def turns_all(self, who):
        while int(self.works(who, "SELECT core_turn_next(1000)")) >= 1000: pass
        return "yes"

    def how_tied(self, who, one, other):
        """which of the two the link goes out from, and who made it"""
        name = {str(id): name for name, id in self.ids.items()}
        rows = self.database.owner.execute("SELECT src, by FROM link WHERE kind = 452 AND %s IN (src, dst) AND %s IN (src, dst)", (self.ids[one], self.ids[other])).fetchall()
        return ", ".join("from %s, by %s" % (name[str(src)], name[str(by)]) for src, by in rows) or "not at all"

    def goes_round(self, who):
        self.database.owner.execute("DELETE FROM cursor WHERE reader = %s AND what = 'upkeep'", (WORKER,))
        self.works(who, "SELECT core_let_go(100)")
        return "yes"

    def days_go_by(self, who, days):
        """all that is there is so much older, and on each day the Worker goes its round"""
        owner = self.database.owner
        for _ in range(int(days)):
            with owner.transaction():
                owner.execute("SET LOCAL session_replication_role = replica")
                owner.execute("UPDATE node SET at = at - interval '25 hours'")
                owner.execute("UPDATE fact SET at = at - interval '25 hours'")
                owner.execute("DELETE FROM cursor WHERE reader = %s AND what = 'upkeep'", (WORKER,))
            self.works(who, "SELECT core_let_go(100)")
        return "yes"

    def is_there(self, who, name):
        rows = self.database.owner.execute("SELECT ended IS NULL FROM node WHERE id = %s", (self.ids[name],)).fetchall()
        return "gone" if not rows else "yes" if rows[0][0] else "ended"


VERBS = {
    r"puts in %s at (.+)" % WHICH: Story.puts_in,
    r"looks at %s at (.+)" % WHICH: lambda s, who, name, version, changed, group: s.looks(who, sent(name, version, changed), group),
    r"asks for their Tools": Story.tools,
    r"gives (\w+) a look at (\S+) by hand": lambda s, who, whom, name: s.lets(whom, "see", s.node_of(name)),
    r"opens (\S+)": Story.sees,
    r"asks why the Automations of (\w+) do not run": Story.why_not,
    r"asks whether the Account (\w+) sees (\S+)": Story.its_account_sees,
    r"asks whether the Account (\w+) makes something": Story.its_account_makes,
    r"lets the Account (\w+) change in (\w+)": Story.lets_its_account_change,
    r"keeps (\S+)": Story.keeps,
    r"keeps (\S+), signed in again": lambda s, who, group: s.keeps(who, group, fresh=True),
    r"asks (\w+) into (\S+)": Story.asks_in,
    r"writes (\w+), a (\w+) with (\w+)%s" % PLACE: Story.writes,
    r"writes (\w+), a (\w+) with (\w+)%s, by a key" % PLACE: lambda s, who, *what: s.writes(who, *what, through="machine"),
    r"writes (\w+), a (\w+) with (\w+)%s, by the Tool (\w+)" % PLACE: lambda s, who, *what: s.by_tool(who, what[-1], Story.writes, *what[:-1]),
    r"opens what the Account (\w+) made": Story.sees_made,
    r"ties a Journey of theirs to (\S+)": lambda s, who, name: s.ask(who, "INSERT INTO link (src, dst, kind) SELECT id, %s, 6 FROM core_make_at(NULL, %s) RETURNING 'yes'", s.node_of(name),
                                                                     json.dumps({"kind": "Journey", "line": "made up"})),
    r"switches (\S+) off": Story.switches_off,
    r"asks which is the narrower, (.+) or (.+)": Story.narrower,
    r"asks where (\S+) works, begun in (.+)": Story.works_in,
    r"asks whether (\S+) is there": Story.is_brought,
    r"ends (\w+)": Story.ends,
    r"sets (\S+) to (\d+)": Story.sets,
    r"goes its round": Story.goes_round,
    r"gives (\w+) a look at (\w+), their own": lambda s, who, whom, name: s.lets(whom, "see", s.ids[name]),
    r"ties (\w+) to (\w+) by the link (\d+)": Story.ties,
    r"asks how (\w+) and (\w+) are tied": Story.how_tied,
    r"turns Nodes to the new form until nothing is left": Story.turns_all,
    r"ties (\w+) to (\w+) by the link (\d+), by a key": lambda s, who, name, to, code: s.ties(who, name, to, code, through="machine"),
    r"stamps (\w+) by a key": lambda s, who, name: s.stamps(who, name, through="machine"),
    r"stamps (\w+) by the Tool (\w+)": lambda s, who, name, tool: s.by_tool(who, tool, Story.stamps, name),
    r"writes (\w+), a Sitter with the picture (\w+)": Story.names,
    r"goes (\d+) rounds?, a day apart": Story.days_go_by,
    r"looks whether (\w+) is there": Story.is_there,
    r"asks for the Memos of their Group": Story.own,
    r"opens the Memos of the Group of (\w+)": Story.sees_own_of,
    r"makes the Collection (\w+) in (Acme(?: Sales)?)": Story.makes_collection,
    r"makes (\w+)": Story.makes,
    r"makes (\w+) into (\w+)": Story.makes,
    r"makes (\w+) into (\w+) and (\w+)": Story.makes,
    r"makes (\w+) into (\w+), by a name of (Acme(?: Sales)?)": lambda s, who, name, into, group: s.makes(who, name, into, names_of=group),
    r"makes (\w+) into the Memos of their Group": lambda s, who, name: s.makes(who, name, "collection:notes/memos"),
    r"looks for (\w+)": lambda s, who, name: "yes" if s.ask(who, "SELECT true FROM core_access(ARRAY[%s::uuid])", s.ids[name]) else "no such Node",
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="packages"))
