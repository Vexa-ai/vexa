"""The story of reading.txt: finding, counting, opening and hearing what changed. It runs on core/sql up to reading, and nothing that comes after it. One file, longer than most: one story, in which each line rests on those before it."""
import json
import pathlib
import time

from shared.stand import people
from shared.stand.database import play

IN, OWNED_BY, LIES_IN, LIMITED_TO_SEE, PAGE = 5, 6, 7, 12, 2
TIED, PLACED = 100, 101                      # two links as a Package would declare them
WORKER = "00000000-0000-0000-0000-000000000002"
FIND = "SELECT id, place FROM core_find(%s, %s, %s::jsonb, %s, NULL, %s, %s, %s::jsonb, %s, %s::jsonb)"


class Story:
    """the names of the story and their ids; everything is done by whoever stands at the front of the line"""

    def __init__(self, database):
        self.database = database
        self.ids = {name: account["id"] for name, account in people.accounts().items()}
        self.heard, self.remembered = {}, None

    def ask(self, who, sql, *values):
        with self.database.as_caller(self.ids[who]) as write:
            answer = write.execute(sql, values)
            return answer.fetchall() if answer.description else []

    def named(self, ids):
        names = {str(id): name for name, id in self.ids.items()}
        ids = [str(id) for id in ids]
        return "one came twice" if len(set(ids)) != len(ids) else ", ".join(names.get(id, "?") for id in ids) or "nothing"

    # ---- writing

    def writes(self, who, kind, name, **more):
        self.ids[name] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s)", json.dumps({"kind": kind.capitalize(), "name": name, **more}))[0][0]
        return "yes"

    def rewrites(self, who, node, name, due):
        text = json.dumps({"kind": "Task", "name": name, "due": due})
        return "yes" if self.ask(who, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s RETURNING rev", text, self.ids[node]) else "not there"

    def ties(self, who, source, target, kind):
        self.ask(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", self.ids[source], self.ids[target], kind)
        return "yes"

    def unties(self, who, source, target, kind):
        return "yes" if self.ask(who, "SELECT true WHERE core_end_link(%s, %s, %s)", self.ids[source], self.ids[target], kind) else "not there"

    def notes(self, who, name):
        self.ask(who, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note')", self.ids[name], json.dumps({"kind": "noted"}))
        return "yes"

    # ---- finding

    def finds(self, who, kind=None, words=None, field=None, value=None, within=None, order=None, ended=False, linked=None, most=PAGE):
        cond = json.dumps({"op": "eq", "args": [{"op": "get", "args": ["record." + field]}, value]}) if field else None
        found, place = [], None
        while True:
            *page, (_, place) = self.ask(who, FIND, kind, words, cond, self.ids[within] if within else None, order, ended, json.dumps(place) if place else None, most,
                                          json.dumps(linked) if linked else None)
            found += [id for id, _ in page]
            if place is None: return self.named(found)

    def tied(self, to, placed=False, back=False):
        """one way of core_find: what is tied to one of these, or to what is placed in one of these, however deep"""
        steps = [{"kind": TIED, "way": "in" if back else "out", "upto": 1}] + ([{"kind": PLACED, "way": "out", "upto": 5}] if placed else [])
        return {"to": [str(self.ids[name]) for name in to.split(" or ")], "steps": steps}

    def either(self, to, land): return {"any": [self.tied(to), self.tied(land, placed=True)]}

    def counts(self, who, linked=None):
        return str(self.ask(who, "SELECT core_tally(%s, NULL, NULL, NULL)", json.dumps({"kind": "Task", "linked": linked}))[0][0]["counted"])

    # ---- a Node that strangers tie theirs to

    def lets_everybody_see(self, who, name):
        with self.database.as_caller(self.ids[who], fresh=True) as write:
            write.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (self.ids[name], people.ALL, LIES_IN))
        return "yes"

    def only_they_see(self, who, name):
        with self.database.as_caller(self.ids[who], fresh=True) as write:
            return "yes" if write.execute("SELECT true WHERE core_end_link(%s, %s, %s)", (self.ids[name], people.ALL, LIES_IN)).fetchall() else "not there"

    def ties_many(self, who, many, to):
        """Past every guard, for the time it would take: what the database makes of such writes is put there with them."""
        owner, me = self.database.owner, self.ids[who]
        with owner.transaction():
            owner.execute("SET LOCAL session_replication_role = replica")
            owner.execute("""WITH made AS (INSERT INTO node (body, by, owner, stands, holders)
                                           SELECT '{"kind": "Task", "name": "Many"}', %(me)s::uuid, %(me)s::uuid, core_group_of_their_own(%(me)s), ARRAY[core_group_of_their_own(%(me)s)]
                                             FROM generate_series(1, %(many)s) RETURNING id)
                             INSERT INTO link (src, dst, kind, by) SELECT id, %(to)s::uuid, %(tied)s::smallint, %(me)s::uuid FROM made""",
                          {"me": me, "many": int(many), "to": self.ids[to], "tied": TIED})
        owner.execute("ANALYZE node, link")
        return "yes"

    def all_of(self, who, name):
        """its version and time, what is tied to it, and how much was gone through for the last page"""
        lines = self.pages(who, "SELECT id, looked, place FROM core_links_of(%s, NULL, 'in', %s::jsonb, %s)", self.ids[name])
        return self.ask(who, "SELECT rev, at FROM core_read_nodes(ARRAY[%s::uuid], '{}')", self.ids[name]), [(str(id), looked) for id, looked, _ in lines]

    def remembers(self, who, name):
        self.remembered = self.all_of(who, name)
        return self.by_name(id for id, _ in self.remembered[1][:-1])

    def is_as_remembered(self, who, name): return "yes" if self.all_of(who, name) == self.remembered else "no longer"

    def asks_to_change_in(self, who, whom, group):
        self.ask(who, 'SELECT core_invite("group" => %s, who => %s, gives => %s)', self.ids[group], str(self.ids[whom]), "change")
        return "yes" if self.ask(whom, 'SELECT core_accept("group" => %s)', self.ids[group])[0][0] else "it was so already"

    def writes_and_files(self, who, name, group, box):
        """in one write"""
        with self.database.as_caller(self.ids[who]) as write:
            [(id,)] = write.execute("SELECT id FROM core_make_at(NULL, %s, beside => %s)", (json.dumps({"kind": "Task", "name": name}), self.ids[group])).fetchall()
            write.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (id, self.ids[box], IN))
        self.ids[name] = id
        return "yes"

    def was_filed(self, who, name):
        """how many such places it says to whoever reads it"""
        lines = self.ask(who, "SELECT facts->'lines' FROM core_read_nodes(ARRAY[%s::uuid], '{\"facts\": {\"kinds\": [\"link.add\"], \"most\": 50}}')", self.ids[name])[0][0]
        return {0: "nothing", 1: "one"}.get(sum(line["body"]["kind"] == IN for line in lines), "many")

    def was_tied(self, who, name):
        lines = self.ask(who, "SELECT facts->'lines' FROM core_read_nodes(ARRAY[%s::uuid], '{\"facts\": {\"kinds\": [\"link.add\"], \"most\": 50}}')", self.ids[name])[0][0]
        return {0: "nothing", 1: "one"}.get(sum(line["body"]["kind"] in (TIED, OWNED_BY) for line in lines), "many")

    def reads_few(self, who, name, bound=2100):          # links_into_look_most: up to so many are counted, and their own
        """how many lines of the links of Packages the database went through for one search, counted by itself"""
        read = "SELECT coalesce(sum(seq_tup_read + idx_tup_fetch), 0) FROM pg_stat_xact_all_tables WHERE relname = 'link_other'"
        with self.database.as_caller(self.ids[who]) as write:
            write.execute(FIND, ("Task", None, None, None, None, False, None, PAGE, json.dumps([self.tied(name)]))).fetchall()
            many = write.execute(read).fetchone()[0]
        return "yes" if many < int(bound) else "%d" % many

    def is_told_many(self, who, many, name):
        """Past every guard, for the time it would take: what somebody says of a Node."""
        with self.database.owner.transaction():
            self.database.owner.execute("SET LOCAL session_replication_role = replica")
            self.database.owner.execute("INSERT INTO fact (node, source, body, by) SELECT %s, 'manual', '{\"kind\": \"said\"}', %s FROM generate_series(1, %s)",
                                        (self.ids[name], self.ids[who], int(many)))
        return "yes"

    def works_out_once(self, who, name):
        """who asks is not worked out for every Fact: with a long history that alone held the whole Brain up"""
        asked = "SELECT coalesce(sum(calls), 0) FROM pg_stat_xact_user_functions WHERE funcname = 'core_for_myself'"
        with self.database.as_caller(self.ids[who]) as write:
            write.execute("RESET SESSION AUTHORIZATION")          # only the owner may count calls
            write.execute("SET LOCAL track_functions = 'all'")
            [(told,)] = write.execute("SELECT jsonb_array_length((facts->'lines')::jsonb) FROM core_read_nodes(ARRAY[%s::uuid], '{\"facts\": {\"most\": 100}}')", (self.ids[name],)).fetchall()
            [(calls,)] = write.execute(asked).fetchall()
        return "%d Facts" % told if calls < 10 else "%d Facts, and %d times who asks" % (told, calls)

    def ties_at_once(self, who, name, to, other):
        """the other one's write is not over yet; whoever had to wait for it would be stopped here"""
        self.writes(other, "task", "Another")
        with self.database.as_caller(self.ids[other]) as first:
            first.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (self.ids["Another"], self.ids[to], TIED))
            with self.database.as_caller(self.ids[who]) as second:
                second.execute("SET LOCAL lock_timeout = '2s'")
                second.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (self.ids[name], self.ids[to], TIED))
        return "yes"

    def lets(self, _, whom, right, name):
        self.database.lets(self.ids[whom], right, self.ids[name])
        return "yes"

    def gives_to_a_group(self, who, whom, group):
        """as it stands when it was given by somebody who keeps both, and is gone"""
        with self.database._by_itself() as write: write.execute("INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, 2, %s)", (self.ids[whom], self.ids[group], self.ids[who]))
        return "yes"

    def lets_no_more(self, _, whom, name):
        self.database.lets_no_more(self.ids[whom], self.ids[name])
        return "yes"

    def sets(self, who, key, many):
        with self.database.as_caller(self.ids[who], fresh=True) as write: write.execute("SELECT core_set_setting(%s, %s)", (key, many))
        return "yes"

    # ---- Rights and links

    def who_has_a_right(self, who, name):
        """page by page, as the Node is read with its Rights"""
        found, place = [], None
        while True:
            lines = self.ask(who, "SELECT rights FROM core_read_nodes(ARRAY[%s::uuid], %s)", self.ids[name], json.dumps({"rights": {"most": PAGE, **({"after": place} if place else {})}}))
            if not lines: return "not there"
            [(page,)] = lines
            found, place = found + [line["holder"] for line in page["lines"]], page["place"]
            for line in page["lines"]:                      # a Group they do not see is told by its name as well
                assert line.get("name", self.by_name([line["holder"]])) == self.by_name([line["holder"]]), "told by another name: %r" % line
            if place is None: return self.by_name(found)

    def proves(self, who, address):
        with self.database.as_caller(WORKER, through="signin") as write: write.execute("SELECT core_came_for(%s, %s)", (address, self.ids[who]))
        return "yes"

    def asks_in(self, who, address, group):
        self.ask(who, "SELECT core_invite(%s, %s)", self.ids[group], address)
        return "yes"

    def gave(self, who, name):
        lines = self.ask(who, "SELECT holder, address FROM core_rights_given(NULL, 50) WHERE node = %s", self.ids[name])
        return ", ".join(sorted(address or self.named([holder]) for holder, address in lines))

    def pages(self, who, sql, node):
        """every line of all pages, and the last line of the last one; none when the Node is not seen"""
        found, place = [], None
        while True:
            lines = self.ask(who, sql, node, json.dumps(place) if place else None, PAGE)
            if not lines: return []
            *page, end = lines
            found, place = found + page, end[-1]
            if place is None: return [*found, end]

    def by_name(self, ids):
        return ", ".join(sorted(self.named(ids).split(", ")))

    # ---- opening

    def opens(self, who, name):
        lines = self.ask(who, "SELECT body FROM core_read_nodes(ARRAY[%s::uuid], '{\"body\": true}')", self.ids[name])
        return said(lines[0][0]) if lines else "not there"

    def reads_version(self, who, rev, name):
        lines = self.ask(who, "SELECT body FROM core_text_at(%s, %s)", self.ids[name], int(rev))
        return said(lines[0][0]) if lines else "nothing"

    def opens_edits(self, who, name):
        lines = self.ask(who, "SELECT facts->'lines' FROM core_read_nodes(ARRAY[%s::uuid], '{\"facts\": {\"kinds\": [\"node.edit\"]}}')", self.ids[name])[0][0]
        return "; ".join(said(line["body"]["prev"]) for line in lines) or "nothing"

    # ---- what changed

    def numbers(self):
        with self.database.as_caller(WORKER, through="worker") as worker: worker.execute("SELECT core_number_changes(1000)")

    def goes_on_from_now(self, who):
        self.numbers()
        self.heard[who] = self.ask(who, "SELECT number FROM core_changes(NULL, NULL, 50)")[0][0]
        return "nothing"

    def hears(self, who):
        """page by page to the end; a Node that changed twice is named once, and only what this story wrote"""
        self.numbers()
        nodes, more, after = [], True, self.heard[who]
        while more:
            *page, end = self.ask(who, "SELECT number, node, more FROM core_changes(%s, NULL, %s)", after, PAGE)
            numbers = [number for number, _, _ in page]
            if numbers != sorted(set(numbers)) or (numbers and numbers[0] <= after): return "out of order"
            nodes += [str(node) for _, node, _ in page]
            after, more = end[0], end[2]
        self.heard[who] = after
        written = {str(id) for name, id in self.ids.items() if name not in people.accounts()}
        return self.named(dict.fromkeys(node for node in nodes if node in written))

    def writes_slowly(self, who, slow, fast):
        """the slow write begins first and ends last: the other one is written, numbered and heard of meanwhile"""
        with self.database.as_caller(self.ids[who]) as write:
            self.ids[slow] = write.execute("SELECT id FROM core_make_at(NULL, %s)", (json.dumps({"kind": "Task", "name": slow}),)).fetchone()[0]
            self.writes(who, "task", fast)
            return self.hears(who)


def said(text):
    record = json.loads(text)
    return "%s, %s" % (record["name"], record["due"])


VERBS = {
    r"writes the (task|collection) (\w+)": Story.writes,
    r"writes the (task) (\w+) due (\S+)": lambda s, who, kind, name, due: s.writes(who, kind, name, due=due),
    r"writes the (task) (\w+) of size ([\d.]+)": lambda s, who, kind, name, size: s.writes(who, kind, name, size=json.loads(size)),
    r"makes of (\w+) the task (\w+) due (\S+)": Story.rewrites,
    r"lets everybody see (\w+)": Story.lets_everybody_see,
    r"takes back that everybody sees (\w+)": Story.only_they_see,
    r"lets (\w+) see (\w+)": lambda s, who, whom, name: s.lets(who, whom, "see", name),
    r"makes the Group (\w+)": lambda s, who, name: s.writes(who, "group", name),
    r"asks (\S+@\S+) into (\w+)": Story.asks_in,
    r"proves the address (\S+)": Story.proves,
    r"has for (\w+) a Right in (\w+)": Story.gives_to_a_group,
    r"ends the Right of (\w+) in (\w+)": lambda s, who, whom, group: "yes" if s.ask(who, "SELECT core_end_link(%s, %s, 2)", s.ids[whom], s.ids[group])[0][0] else "no",
    r"says yes to (\w+)": lambda s, who, name: "yes" if s.ask(who, "SELECT core_accept(%s)", s.ids[name])[0][0] else "it was so already",
    r"asks what they gave on (\w+)": Story.gave,
    r"takes from (\w+) the Right on (\w+)": Story.lets_no_more,
    r"puts (\w+) in (\w+)": lambda s, who, name, box: s.ties(who, name, box, IN),
    r"takes (\w+) out of (\w+)": lambda s, who, name, box: s.unties(who, name, box, IN),
    r"notes something on (\w+)": Story.notes,
    r"ends (\w+)": lambda s, who, name: "yes" if s.ask(who, "SELECT core_end_node(%s, 'over')", s.ids[name])[0][0] else "it was so already",
    r"finds Tasks": lambda s, who: s.finds(who, "Task"),
    r"finds Tasks, the ended too": lambda s, who: s.finds(who, "Task", ended=True),
    r"finds Tasks in (\w+)": lambda s, who, box: s.finds(who, "Task", within=box),
    r"finds Tasks in (\w+) in the order of (\S+)": lambda s, who, box, order: s.finds(who, "Task", within=box, order=order),
    r"finds Tasks in the order of (\S+)": lambda s, who, order: s.finds(who, "Task", order=order),
    r"finds Tasks in the order of (\S+), three at a time": lambda s, who, order: s.finds(who, "Task", order=order, most=3),
    r"finds Tasks where (\w+) is (\S+)": lambda s, who, field, value: s.finds(who, "Task", field=field, value=float(value) if field == "size" else value),
    r"finds all with the words (.+)": lambda s, who, words: s.finds(who, words=words),
    r"asks who has a Right on (\w+)": Story.who_has_a_right,
    r"counts Tasks": Story.counts,
    r"ties (\w+) to (\w+)": lambda s, who, name, to: s.ties(who, name, to, TIED),
    r"lets (\w+) belong to (\w+)": lambda s, who, name, to: s.ties(who, name, to, OWNED_BY),
    r"places (\w+) in (\w+)": lambda s, who, name, to: s.ties(who, name, to, PLACED),
    r"finds Tasks tied to (\w+|\w+ or \w+)": lambda s, who, to: s.finds(who, "Task", linked=[s.tied(to)]),
    r"finds Tasks tied to (\w+) and to (\w+)": lambda s, who, to, also: s.finds(who, "Task", linked=[s.tied(to), s.tied(also)]),
    r"finds Tasks tied to (\w+) in the order of (\S+)": lambda s, who, to, order: s.finds(who, "Task", order=order, linked=[s.tied(to)]),
    r"finds Tasks tied to (\w+), with the words (.+)": lambda s, who, to, words: s.finds(who, "Task", words=words, linked=[s.tied(to)]),
    r"finds Tasks tied to what is placed in (\w+)": lambda s, who, to: s.finds(who, "Task", linked=[s.tied(to, placed=True)]),
    r"finds Tasks tied to (\w+), or to what is placed in (\w+)": lambda s, who, to, land: s.finds(who, "Task", linked=[s.either(to, land)]),
    r"finds Tasks tied to (\w+), or to what is placed in (\w+), and to (\w+)": lambda s, who, to, land, also: s.finds(who, "Task", linked=[s.either(to, land), s.tied(also)]),
    r"counts Tasks tied to (\w+), or to what is placed in (\w+)": lambda s, who, to, land: s.counts(who, [s.either(to, land)]),
    r"finds what (\w+) is tied to": lambda s, who, name: s.finds(who, linked=[s.tied(name, back=True)]),
    r"counts Tasks tied to (\w+)": lambda s, who, to: s.counts(who, [s.tied(to)]),
    r"ties (\d+) more to (\w+)": Story.ties_many,
    r"looks at all of (\w+), and remembers it": Story.remembers,
    r"looks at all of (\w+), and it is as remembered": Story.is_as_remembered,
    r"asks what was tied to (\w+)": Story.was_tied,
    r"asks (\w+) to change in (\w+), and they come": Story.asks_to_change_in,
    r"limits (\w+) in (\w+) to see": lambda s, who, whom, group: s.ties(who, whom, group, LIMITED_TO_SEE),
    r"writes the task (\w+) in (\w+) and puts it in (\w+), in one write": Story.writes_and_files,
    r"asks where (\w+) was filed": Story.was_filed,
    r"says (\d+) things about (\w+)": lambda s, who, many, name: s.is_told_many(who, many, name),
    r"reads the last 100 Facts of (\w+)": Story.works_out_once,
    r"lets (\d+) links into a Node be read as they stand": lambda s, who, many: s.sets(who, "links_into_look_most", many),
    r"lets (\d+) be sorted at once": lambda s, who, many: s.sets(who, "find_sort_most", many),
    r"goes through few links to find what is tied to (\w+)": Story.reads_few,
    r"goes through no more than a page looks at to find what is tied to (\w+)": lambda s, who, name: s.reads_few(who, name, 7100),      # links_look_most, those counted before, and their own
    r"ties (\w+) to (\w+) while (\w+) ties another to it": Story.ties_at_once,
    r"opens (\w+)": Story.opens,
    r"reads version (\d+) of (\w+)": Story.reads_version,
    r"opens the edits of (\w+)": Story.opens_edits,
    r"goes on from now": Story.goes_on_from_now,
    r"hears what changed": Story.hears,
    r"writes (\w+) while (\w+) is written and heard of": Story.writes_slowly,
    r"asks as the Worker which Nodes changed": lambda s, who: str(s.ask(who, "SELECT upto FROM core_changed_nodes(NULL, 10)")),
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="reading"))
