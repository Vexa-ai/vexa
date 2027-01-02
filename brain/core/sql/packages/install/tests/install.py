"""The story of install.txt: a Package is looked at, put in, changed and taken out. It runs on core/sql up to packages."""
import json
import pathlib
import time

from core.sql.packages.install.tests.made_up import ALL, PART_OF, package
from shared.stand import people
from shared.stand.database import play

INSTALL = "SELECT core_install(packages => %s::json, at_group => %s, seen => %s, only_these => %s, decided => %s, try_only => %s)"
WORKER = people.WORKER


def told(answer):
    """what would happen, in one line: how many of each sort, and what is in the way"""
    many = {}
    for line in answer["changes"]: many[line["change"]] = many.get(line["change"], 0) + 1
    for line in answer["access"]: many[line["moves"]] = many.get(line["moves"], 0) + 1
    if any("linked" in line for line in answer["changes"]): many["still tied to it"] = sum(line.get("linked", 0) for line in answer["changes"])
    for name in ("turns", "left", "do_not_run"):
        if answer[name]: many[name] = len(answer[name])
    said = ["%s %d" % one for one in many.items()] + ["in the way: " + why for why in sorted({line["what"] for line in answer["in_the_way"]})]
    return ", ".join(said) or "nothing"


def said(answer):
    """what a yes hangs on, in one line"""
    lines = []
    for one in answer["says"] + answer["contents"]:
        lines += ["now " + line for line in one.get("now", [])] + ["no more " + line for line in one.get("no_more", [])]
        if "code" in one: lines.append("code +%(come)d -%(go)d" % one["code"])
    return "; ".join(lines) or "nothing"


class Story:
    """the ids of the story, and the last look: its request goes in with the number that was seen"""

    def __init__(self, database):
        self.database = database
        self.ids = {"all": ALL, "the worker": WORKER, **{name: account["id"] for name, account in people.accounts().items()}}
        self.looked = self.answer = None

    def ask(self, who, sql, *values, **said):
        with self.database.as_caller(self.ids[who], **{"through": "worker" if who == "the worker" else "browser", **said}) as write:
            row = write.execute(sql, values).fetchone()
        return row[0] if row else None

    def install(self, who, request, group, decided=None, seen=None, only=None):
        return self.ask(who, INSTALL, json.dumps([request]), self.ids[group], seen, only, decided and json.dumps(decided), False, fresh=True)

    def looks(self, who, request, group, decided=None, tell=told):
        with self.database.as_caller(self.ids[who], through="tries") as write:
            answer = write.execute(INSTALL, (json.dumps([request]), self.ids[group], None, None, decided and json.dumps(decided), True)).fetchone()[0]
            self.looked, self.answer = (request, group, decided, answer["seen"]), answer
            write.execute("ROLLBACK")
        return tell(answer)

    def fits(self, kind): return next("%d, and %d do not fit" % (line["nodes"], line["misfits"]) for line in self.answer["fit"] if line["kind"] == kind)

    def keeps_a_look(self, who, request, group):
        """what the API never does: it lets the look stand"""
        with self.database.as_caller(self.ids[who], through="tries") as write:
            write.execute(INSTALL, (json.dumps([request]), self.ids[group], None, None, None, True))
        return "kept"

    def puts_in_what_was_seen(self, who):
        request, group, decided, seen = self.looked
        self.install(who, request, group, decided, seen=seen)
        return "done"

    def puts_it_in_when_counted(self, who, group, name, version):
        """A look is taken back, and PostgreSQL counts what is left of it: nearly nothing, in large tables. The write does what the look did, so it gets three times as long and no more"""
        began = time.monotonic()
        self.looks(who, sent(name, version), group)
        most = 3 * (time.monotonic() - began)
        self.database.owner.execute("ANALYZE")
        request, _, _, seen = self.looked
        with self.database.as_caller(self.ids[who], fresh=True) as write:
            write.execute("SELECT set_config('statement_timeout', %s, true)", ("%dms" % (most * 1000),))
            write.execute(INSTALL, (json.dumps([request]), self.ids[group], seen, None, None, False))
        return "done"

    def keeps_versions(self, who, many):
        self.ask(who, "SELECT core_set_setting('package_versions_kept', %s::jsonb)", many, fresh=True)
        return "yes"

    def has(self, who, group):
        rows = self.database.owner.execute("SELECT i.body->>'name', i.body->>'version' FROM core_installed() i WHERE i.at_group = %s AND NOT i.gone ORDER BY 1", (self.ids[group],)).fetchall()
        return ", ".join("%s %s" % row for row in rows) or "nothing"

    def node_of(self, name):
        """what a Package brought, from the list on the Package itself"""
        return self.database.owner.execute("SELECT o.key FROM core_installed() i CROSS JOIN LATERAL jsonb_each_text(i.body->'owns') o WHERE o.value = %s", (name,)).fetchone()[0]

    def writes(self, who, name, kind, field, group=None, **said):
        """in the Group that is named, else in the one they have for themselves"""
        self.ids[name] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s, %s)", json.dumps({"kind": kind, field: "made up"}), group and self.ids[group], **said)
        return "yes"

    def ties(self, who, name, to):
        self.ask(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s) RETURNING kind", self.ids[name], self.node_of(to), PART_OF)
        return "yes"

    def changes(self, who, name):
        node = self.node_of(name)
        with self.database.as_caller(self.ids[who]) as write:
            changed = write.execute("UPDATE node SET body = body || ' ', rev = rev + 1 WHERE id = %s", (node,)).rowcount
        return "yes" if changed else "no"

    def ends(self, who, name):
        return "yes" if self.ask(who, "SELECT core_end_node(node => %s, why => 'over')", self.node_of(name)) else "it was so already"

    def gives_an_owner(self, who, name, owner):
        """what has an owner ends with it, and the Brain ends it then"""
        self.ask(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 6) RETURNING kind", self.node_of(name), self.ids[owner])
        return "yes"

    def files(self, who, name, package):
        """what is filed in a Package counts as brought by it"""
        package = self.database.owner.execute("SELECT i.id FROM core_installed() i WHERE i.body->>'name' = %s", (package,)).fetchone()[0]
        self.ask(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5) RETURNING kind", self.ids[name], package)
        return "yes"

    def lets(self, whom, right, node):
        """by hand: such a Right goes through no Package"""
        self.database.lets(self.ids[whom], right, node)
        return "yes"

    def reads(self, who, name):
        body = json.loads(self.database.owner.execute("SELECT body FROM node WHERE id = %s", (self.ids[name],)).fetchone()[0])
        return ", ".join(sorted(set(body) - {"kind"}))

    def works(self, who, sql):
        with self.database.owner.transaction():
            self.database.owner.execute("SELECT core_act_as(account => %s, through => 'worker')", (WORKER,))
            return str(self.database.owner.execute(sql).fetchone()[0])


def sent(name, version=None, changed=None): return package(name, version, bool(changed))


WHICH = r"(\w+) (\d+)( with other words)?"
PLACE = "(?:, in (Acme(?: Sales)?))?"
VERBS = {
    r"looks at %s at (.+)" % WHICH: lambda s, who, name, version, changed, group: s.looks(who, sent(name, version, changed), group),
    r"reads what %s would do at (.+)" % WHICH: lambda s, who, name, version, changed, group: s.looks(who, sent(name, version, changed), group, tell=said),
    r"lets a look at %s at (.+) stand" % WHICH: lambda s, who, name, version, changed, group: s.keeps_a_look(who, sent(name, version, changed), group),
    r"reads of the look how many (\w+) there are": lambda s, who, kind: s.fits(kind),
    r"looks what goes with (\w+) from (\w+)": lambda s, who, name, group: s.looks(who, sent(name), group),
    r"looks what goes with (\w+) from (\w+), and (\d+) (\w+) stay": lambda s, who, name, group, many, kind: s.looks(who, sent(name), group, {name: {kind: {"do": "stay", "nodes": int(many)}}}),
    r"looks at the way back to (\w+) (\d+) as (\d+) at (.+)": lambda s, who, name, earlier, version, group: s.looks(who, {"name": name, "version": version, "back_to": earlier}, group),
    r"keeps (\d+) earlier versions? whole": Story.keeps_versions,
    r"puts in what they saw": Story.puts_in_what_was_seen,
    r"puts in (\w+) (\d+) at (.+), once PostgreSQL has counted what a look left": lambda s, who, name, version, group: s.puts_it_in_when_counted(who, group, name, version),
    r"puts in %s at (.+), if only (.+)" % WHICH: lambda s, who, name, version, changed, group, only: told(s.install(who, sent(name, version, changed), group, only=only.split(" and "))),
    r"asks what (.+) has": Story.has,
    r"writes (\w+), a (\w+) with (\w+)%s" % PLACE: Story.writes,
    r"ties (\w+) to (\S+)": Story.ties,
    r"changes (\S+) by hand": Story.changes,
    r"ends (\S+) by hand": Story.ends,
    r"ties (\S+) by hand to its owner (\w+)": Story.gives_an_owner,
    r"files (\w+) by hand in the Package (\w+)": Story.files,
    r"lets (\w+) change (\S+) by hand": lambda s, who, whom, name: s.lets(whom, "change", s.node_of(name)),
    r"reads the fields of (\w+)": Story.reads,
    r"turns Nodes to the new form": lambda s, who: s.works(who, "SELECT core_turn_next(10)"),
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="packages"))
