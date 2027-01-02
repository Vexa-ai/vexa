"""The story of health.txt: each fault is planted, seen, and where it can be, made good."""
import json
import pathlib
import time

from shared import postgres
from shared.stand import people
from shared.stand.database import play

SEE, IN = 2, 5
WORKER = "00000000-0000-0000-0000-000000000002"
NOBODY = "00000000-0000-4000-8000-00000000dead"            # the id of nothing
AT_OFFER = "node = %(Offer)s AND within = %(Archive)s"
SPOIL = {
    "inside: a row gone": "DELETE FROM inside WHERE " + AT_OFFER,
    "inside: a row too many": "INSERT INTO inside (node, within, paths) VALUES (%(Alone)s, %(Archive)s, 1)",
    "inside: the ways counted wrong": "UPDATE inside SET paths = paths + 1 WHERE " + AT_OFFER,
    "ended": "UPDATE node SET ended = NULL WHERE id = %(Old)s",
    "holders": "UPDATE node SET holders = '{}' WHERE id = %(Offer)s",
}
LINK = "INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, %s, %s)"


class Story:
    def __init__(self, database):
        self.database, self.owner = database, database.owner
        self.ids = {name: account["id"] for name, account in people.accounts().items()}

    # ---- what people do
    def ask(self, who, sql, *values):
        name, _, again = who.partition(", ")
        with self.database.as_caller(self.ids[name], fresh=bool(again)) as write: return write.execute(sql, values).fetchone()

    def make(self, who, name, kind="Note"):
        self.ids[name] = str(self.ask(who, "SELECT id FROM core_make_at(NULL, %s)", json.dumps({"kind": kind, "name": name}))[0])
        return "yes"

    def link(self, who, source, target, kind):
        self.ask(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s) RETURNING kind", self.ids[source], self.ids[target], kind)
        return "yes"

    def tells(self, what):
        with self.database.as_caller(WORKER, through="worker") as write: write.execute("SELECT core_tell_trouble(%s)", (what,))
        return "yes"

    # ---- what goes wrong
    def past_the_guards(self, sql, values):
        """no trigger sees it"""
        with self.owner.transaction():
            self.owner.execute("SET LOCAL session_replication_role = replica")
            return "yes" if self.owner.execute(sql, values).rowcount else "there was nothing to spoil"

    def plant_name(self, who):
        said = json.dumps({"op": "node.create", "key": "plan", "within": NOBODY})
        return self.past_the_guards("INSERT INTO fact (node, body, source, by) VALUES (%s, %s, 'core', %s)", (self.ids["Offer"], said, self.ids["Anna"]))

    # ---- what the machine asks
    def compare(self, who):
        return listed(name for name, differs in self.owner.execute("SELECT * FROM core_check_made()") if differs) or "nothing differs"

    def make_again(self, who):
        self.wait_until_alone()
        return listed("%s %d" % (name, changed) for name, changed, _ in self.owner.execute("SELECT * FROM core_make_again()") if changed) or "nothing"

    def make_again_beside(self, who, other):
        with self.database.as_caller(self.ids[other]) as write:
            write.execute("SELECT 1")
            return self.make_again_now()

    def make_again_now(self): return str(self.owner.execute("SELECT * FROM core_make_again()").fetchall())

    def wait_until_alone(self):
        """a connection that was closed is seen for a moment longer"""
        for _ in range(50):
            if self.owner.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND usesysid IS NOT NULL").fetchone()[0] == 1: return
            time.sleep(0.1)

    def report(self):
        """as the one user who may ask for it"""
        with self.owner.transaction():
            self.owner.execute("SET LOCAL ROLE core_reader")
            return [(name, value, must, left_out) for part, must in self.owner.execute("SELECT part, must_be_nought FROM core_report_parts()").fetchall()
                    for name, value, _, left_out, _ in self.owner.execute("SELECT * FROM core_report(%s)", (part,)).fetchall()]

    def report_while_held(self, who):
        with postgres.connect(dbname=self.database.name) as held, held.transaction():          # as whoever mends the server by hand: the API may not
            held.execute("LOCK TABLE link IN ACCESS EXCLUSIVE MODE")
            [(value, left_out)] = [(value, left_out) for name, value, _, left_out in self.report() if name == "groups_the_worker_got_into"]
        return "groups_the_worker_got_into: " + ("left out" if value is None and left_out else str(value))


def listed(words): return ", ".join(sorted(words))


def wrong(story, who):
    """a part that could not be read counts as wrong too"""
    return listed(name for name, value, must, _ in story.report() if must and value != 0) or "nothing"


VERBS = {
    r"makes the collection (\w+)": lambda s, who, name: s.make(who, name, "Collection"),
    r"writes (\w+)": Story.make,
    r"puts (\w+) into (\w+)": lambda s, who, what, where: s.link(who, what, where, IN),
    r"ends (\w+)": lambda s, who, name: "yes" if s.ask(who, "SELECT core_end_node(%s, 'over')", s.ids[name])[0] else "it was so already",
    r"compares with the truth": Story.compare,
    r"makes it again": Story.make_again,
    r"makes it again while (\w+) is connected": Story.make_again_beside,
    r"spoils (.+)": lambda s, who, what: s.past_the_guards(SPOIL[what], s.ids),
    r"asks what must be nought": wrong,
    r"switches the Worker (true|false)": lambda s, who, on: "yes" if s.ask(who, "SELECT core_set_setting('worker_on', %s::jsonb)", on) else "no",
    r"plants the Worker in Acme": lambda s, who: s.past_the_guards(LINK, (WORKER, s.ids["Acme"], SEE, WORKER)),
    r"plants a name in a place that is gone": Story.plant_name,
    r"says of Acme Sales that nobody kept it before": lambda s, who: s.past_the_guards("INSERT INTO fact (node, source, body, by) VALUES (%s, 'core', '{\"op\": \"group.nobody_kept_it\"}', core_worker_account())", (s.ids["Acme Sales"],)),
    r"asks how many Groups came without a Keeper": lambda s, who: str(next(value for name, value, _, _ in s.report() if name == "groups_nobody_kept_before")),
    r"takes from Acme Sales its only Keeper": lambda s, who: s.past_the_guards("DELETE FROM link WHERE dst = %s AND kind = 4", (s.ids["Acme Sales"],)),
    r"asks what is late": lambda s, who: listed(name for name, value, _, _ in s.report() if name.startswith("late") and value != 0) or "nothing",
    r"keeps a code that ran out long ago": lambda s, who: s.past_the_guards("INSERT INTO pass (key, until) VALUES (repeat('a', 64), now() - interval '9 days')", ()),
    r"keeps an answer from long ago": lambda s, who: s.past_the_guards("INSERT INTO done (account, request, ops, answer, at) VALUES (%s, 'request-1', repeat('a', 64), '[]', now() - interval '5 years')", (s.ids["Anna"],)),
    r"asks for the report while the links are held": Story.report_while_held,
    r"tells that changes were lost": lambda s, who: s.tells("changes_lost"),
    r"asks what went wrong": lambda s, who: str((s.ask(who, "SELECT core_trouble()->>'what'") or ("nothing",))[0]),
    r"asks what went wrong while the disk is full": lambda s, who: str((s.ask(who, "SELECT string_agg(t->>'what', ', ' ORDER BY t->>'what') FROM core_trouble(now()) t") or ("nothing",))[0] or "nothing"),
    r"asks for the report by hand": lambda s, who: str(s.ask(who, "SELECT * FROM core_report('late')")),
    r"makes everything again by hand": lambda s, who: str(s.ask(who, "SELECT * FROM core_make_again()")),
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="health"))
