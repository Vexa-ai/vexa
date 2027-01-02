"""Does a whole Brain come over, and does the move stop where it must?   An older Brain and new databases on a server of shared/load, all in containers. It needs Docker.
One file, longer than most: what is put into the older Brain is what the tests then count in the new one, so whoever changes the one reads the other."""
import json
import os
import subprocess
import unittest

import older                                            # first: it says where the Brain and shared/load lie

from answers.older import Older                          # noqa: E402
from brain import Server, docker                         # noqa: E402

J = json.dumps
ANN, BOB, ITS_BROKER = "0aa00000-0000-4000-8000-000000000101", "0aa00000-0000-4000-8000-000000000102", "0aa00000-0000-4000-8000-000000000103"
GUY = "0aa00000-0000-4000-8000-000000000104"            # their own text says that they are from outside
KIM = "0aa00000-0000-4000-8000-000000000107"            # keeps the Brain, and is a person
MACHINES = "0aa00000-0000-4000-8000-000000000105", "0aa00000-0000-4000-8000-000000000106"                 # as whom two Automations ran
RUN, SESSION, REQUEST = "0aa00000-0000-4000-8000-000000000201", "0aa00000-0000-4000-8000-000000000202", "0aa00000-0000-4000-8000-000000000203"
WORKER, BROKER = "00000000-0000-0000-0000-000000000002", "00000000-0000-0000-0000-000000000003"
MINUTES = 15
WHO_SIGNS_IN = {"OLDER_PEOPLE": "ann@example.test, bob@example.test,keeper@example.test", "OLDER_DOMAINS": "example.test", "OLDER_OPEN": "0"}      # as the settings of the older program had it
OF_THE_IMAGE = "/app/core/move/"


def quoted(value): return "NULL" if value is None else "'%s'" % str(value).replace("'", "''")


class Database:
    """One database of the server, asked with psql beside it."""

    def __init__(self, server, name): self.server, self.name = server, name

    def rows(self, sql, *values, first=""):
        asked = first + sql % tuple(quoted(one) for one in values) + ";"
        done = subprocess.run(["docker", "exec", "-i", self.server.name, "psql", "-X", "-q", "-At", "-F", "|", "-v", "ON_ERROR_STOP=1", "-1",
                               "-U", "postgres", "-d", self.name, "-f", "-"], input=asked, capture_output=True, text=True, timeout=120)
        if done.returncode: raise AssertionError("%s\n%s" % (asked, done.stderr))
        return [line.split("|") for line in done.stdout.splitlines() if line]

    def one(self, sql, *values, **more): return self.rows(sql, *values, **more)[0][0]

    def count(self): return self.rows("SELECT (SELECT count(*) FROM node), (SELECT count(*) FROM link), (SELECT count(*) FROM fact)")


class Filled(Database):
    """The older Brain, and what people did in it: through its own rules, and then the machine's own rows."""

    def by(self, who, sql, *values):
        return self.rows(sql, *values, first="SET LOCAL ROLE core_app; SELECT set_config('core.caller', '%s', true) \\g /dev/null\n" % who)

    def machine(self, sql, *values):
        """No trigger runs."""
        return self.rows(sql, *values, first="SET LOCAL session_replication_role = replica; SET LOCAL ROLE core_owner;\nSELECT set_config('core.caller', '%s', true) \\g /dev/null\n" % ANN)

    def make(self, who, **body):      # in two steps: whoever made one sees it only once the older Brain has given them the Right on it
        return self.by(who, "INSERT INTO node (body) VALUES (%s);\nSELECT id FROM node ORDER BY seq DESC LIMIT 1", J(body))[0][0]

    def link(self, who, source, target, kind): self.by(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", source, target, kind)

    def keeps(self, who): self.machine("INSERT INTO link (src, dst, kind) VALUES (%s, core_operator_group(), 1)", who)

    def fill(self):
        for who, name in ((ANN, "Ann"), (BOB, "Bob"), (KIM, "Kim"), (ITS_BROKER, "the Broker")):
            self.by(who, "SELECT core_node_self(%s) \\g /dev/null\nSELECT 1", J({"kind": "Person", "name": name}))
        self.by(GUY, "SELECT core_node_self(%s) \\g /dev/null\nSELECT 1", J({"kind": "Person", "name": "Guy", "from_outside": True, "email": "Guy@example.test"}))
        box, note, robot, mapping = [self.make(ANN, kind=kind, name=name) for kind, name in (("Collection", "plans"), ("Note", "first"), ("Robot", "counts"), ("Card", "how it is read"))]
        for rev in (2, 3, 4): self.by(ANN, "UPDATE node SET body = %s, rev = %s WHERE id = %s", J({"kind": "Note", "name": "text %d" % rev}), rev, note)
        self.link(ANN, robot, note, 7)                                      # the note could not be ended while the robot lived
        self.link(ANN, note, box, 5), self.link(ANN, BOB, box, 2), self.link(ANN, BOB, mapping, 3)
        self.by(ANN, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, '2099-01-01')", BOB, robot)
        self.by(ANN, "SELECT core_end(%s, 'person')", self.make(ANN, kind="Note", name="ended"))
        self.make(ANN, kind="Section", name="a part of an article")
        for name, word in (("not for a Site", True), ("for anybody", "no")): self.make(ANN, kind="Article", name=name, inside_only=word)
        ahead = dict(kind="Meeting", status="scheduled", started_at="2099-01-01T09:00:00Z", calendar_event="an event")
        self.make(ANN, title="planned, and nobody touched it", **ahead)
        self.by(ANN, "UPDATE node SET body = %s, rev = 2 WHERE id = %s", J({**ahead, "title": "planned, with a goal", "goal": "to agree"}), self.make(ANN, title="planned", **ahead))
        self.make(ANN, kind="Person", name="Carl, a customer")
        self.link(ANN, self.make(ANN, kind="Topic", name="a price list"), self.make(ANN, kind="Topic", name="the price list"), 4)
        self.make(ANN, kind="AgentJob", title="Look it up", stage="claimed", how="with care")
        for kind, how in (("KeyConnection", {"key_in": "bearer", "host": "api.example.test"}), ("OAuthConnection", {"provider": "example"})):
            self.link(ANN, ITS_BROKER, self.make(ANN, kind=kind, why="to read what is new", **how), 2)
        numbered = self.make(ANN, kind="Card", name="how pages with a number are read", next={"arg": "page", "as": "int"})

        machine = self.machine
        machine("INSERT INTO core_setting (key, value) VALUES ('broker_identity', %s) ON CONFLICT (key) DO UPDATE SET value = excluded.value", J(ITS_BROKER))
        machine("INSERT INTO receipt (caller, request, ops, answer) VALUES (%s, 'r1', 'o', '{\"ok\": true}')", ANN)
        machine("INSERT INTO tool_session (id, caller, open_node, lease, leased_at) VALUES (%s, %s, %s, %s, now())", SESSION, ANN, note, J({"job": note, "rev": 4}))
        machine("INSERT INTO run (id, automation, body, by, ended, said) VALUES (%s, %s, '{}', %s, now(), %s)", RUN, robot, ANN,
                J({"kind": "run", "item": RUN, "state": "done", "started": "2026-12-01T10:00:00Z", "wrote": 3}))
        kept = "INSERT INTO run_kept (node, slot, id, body, by, at, since) VALUES (%s, %s, nextval('fact_id_seq'), %s, %s, now(), now())"
        machine(kept, robot, "run", J({"kind": "run", "item": RUN, "state": "done"}), ANN)
        for by, node, place in ((mapping, note, "p3"), (mapping, box, ""), (numbered, note, "20")):
            slot = "cursor:%s:%s" % (node, by)
            machine(kept, robot, slot, J({"kind": slot, "mapping": by, "node": node, "request_id": REQUEST, "value": place}), ANN)
        machine(kept, ANN, "stream_place", J({"kind": "stream_place", "pos": 1}), ANN)
        machine("INSERT INTO run_due (automation, schedule, since, slot) VALUES (%s, '{\"every\": 600}', '2026-12-01', 41)", robot)
        machine("INSERT INTO session_end (session, ends) VALUES ('an ended sign-in', '2099-01-01')")
        machine("INSERT INTO own_delete (start, person, due) VALUES (repeat('a', 64), %s, to_timestamp(4070908800))", BOB)
        self.rows("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", BOB, J({"kind": "delete-start", "hash": "a" * 64, "due": 4070908800}),
                  first="SET LOCAL session_replication_role = replica; SELECT set_config('core.caller', '%s', true) \\g /dev/null\n" % BOB)
        machine("INSERT INTO consent_used (who, consent, at) VALUES (%s, 7, now())", BOB)
        for _ in range(2): machine("INSERT INTO fact (node, body, source) VALUES (%s, '{\"consent_used\": \"7\"}', 'consent-used')", BOB)
        machine("INSERT INTO core_declared_node VALUES (%s)", note)
        self.by(ANN, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'made-up')", note, J({"kind": "learned", "text": "It is so.", "learned_from": "https://example.test/a"}))

        # a Package in two versions: the second has one Kind of the first's two
        keeper = self.one("SELECT id FROM core_operator_id")
        # Ann proved two addresses, one after the other, and no text says either. Guy proved the one their text says. Bob only typed one, and wrote on their own Node what looks like a sign-in
        says = "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')"
        for person, addresses in ((ANN, ("ann.before@example.test", "ann@example.test")), (GUY, ("guy@example.test",)), (KIM, ("keeper@example.test",))):
            proved = self.by(keeper, "SELECT id FROM core_node_key(%s, %s)", "identity:" + person, J({"kind": "PersonIdentity", "of": person}))[0][0]
            self.link(keeper, person, proved, 2)
            for address in addresses: self.by(keeper, says, proved, J({"kind": "verified_email", "email": address, "iss": "https://accounts.example.test", "k": "k"}))
        self.keeps(KIM)
        self.by(BOB, "UPDATE node SET body = %s, rev = 2 WHERE id = %s", J({"kind": "Person", "name": "Bob", "email": "bob@example.test"}), BOB)
        for said in ({"did": "address_proved", "service": "example", "address": "bob@example.test"}, {"kind": "verified_email", "email": "bob@example.test"}): self.by(BOB, says, BOB, J(said))
        for source in ("setting", "switch", "turn", "signin"): self.by(BOB, "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", BOB, J({"kind": "declared", "key": "typed"}), source)
        self.make(ANN, kind="User", name="Nobody")
        machine("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", self.make(ANN, kind="Program", name="a helper"), box)
        first = self.by(keeper, "SELECT id FROM core_node_key('record:desk/first', %s)", J({"kind": "Card", "name": "what everybody begins with"}))[0][0]
        self.link(keeper, self.one("SELECT core_all()"), first, 2)              # as the older install showed what a Package brought for everybody
        versions = [self.make(keeper, kind="Setup", shape="Setup/1", name="Desk", version=number, owns=["record:desk/first", "record:desk/never-made"]) for number in (1, 2)]
        kinds = [self.make(keeper, kind="Kind", name=name, shape="Kind/2", mode="warn", fields={"text": {}}) for name in ("Stamp", "Slip")]
        self.link(keeper, self.make(keeper, kind="GlobalDeclaration", name="closed", key="lease.guard:Stamp", value={}), versions[1], 5)
        for version, some in zip(versions, (kinds, kinds[:1]), strict=True):
            for kind in some: self.link(keeper, kind, version, 5)
            for kind in (110, 2): self.link(keeper, self.one("SELECT core_all()"), version, kind)
        for name, kind in (("People", "Company"), ("Sales", "Deal")):           # both are CRM now, and no CRM is here
            one = self.make(keeper, kind="Setup", shape="Setup/1", name=name, version=1, owns=[])
            self.link(keeper, self.make(keeper, kind="Kind", name=kind, shape="Kind/2", mode="warn", fields={"name": {}}), one, 5)
            for link in (110, 2): self.link(keeper, self.one("SELECT core_all()"), one, link)
        # what an Automation wrote is open to nobody else. Ann may change the one, and nobody the other
        for account in MACHINES:
            self.by(account, "SELECT core_node_self(%s) \\g /dev/null\nSELECT 1", J({"kind": "Identity", "name": "writes"}))
            self.make(account, kind="Note", name="by a machine")
        self.make(ANN, kind="Automation", name="writes", run_as=MACHINES[0])
        machine("SELECT core_change_seq(10000)")
        return note, robot, mapping


class Moves(unittest.TestCase):
    """One older Brain for all of it. The tests go by the alphabet, as the story does; what each needs it makes itself."""

    @classmethod
    def setUpClass(cls):
        cls.server = cls.enterClassContext(Server(what="move"))
        tree = cls.enterClassContext(older.older_tree())
        cls.image = cls.server.image(older.BRAIN, "shared/deploy/images/Dockerfile")
        cls.older = Older(cls.server, tree)
        cls.was = Filled(cls.server, "older")
        cls.note, cls.robot, cls.mapping = cls.was.fill()
        with open(os.path.join(cls.server.folder, "rules"), "w") as f:
            for name in ("rules", "tests/rules.trial"):
                with open(os.path.join(older.BRAIN, "core", "move", name)) as said: f.write(said.read())
        with open(os.path.join(cls.server.folder, "rules")) as said, open(os.path.join(cls.server.folder, "rules-without-a-link"), "w") as f:
            f.writelines(line for line in said if not line.startswith("link_same_as"))

    def new(self, name):
        self.server.new_database(name)
        return Database(self.server, name)

    def begin(self, command, *arguments, to="older", rules="/kept/rules", name=None, server=None):
        """`server`: another than the one of the older Brain. That one cannot be reached from there."""
        server = server or self.server
        settings = {"OLDER_DSN": self.older.owner, "MIGRATE_DSN": server.owner(to), "RULES": rules, **WHO_SIGNS_IN}
        return subprocess.Popen(["docker", "run", "--rm", *server.beside(settings, name or server.another("run")), "--entrypoint", OF_THE_IMAGE + command, self.image, *arguments],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def move(self, command, *arguments, **more):
        """-> (how it ended, {the name of a line: (older, newer)}, all it said)"""
        done = self.begin(command, *arguments, **more)
        said, wrong = done.communicate(timeout=MINUTES * 60)
        lines = [line.split() for line in said.splitlines()]
        return done.returncode, {line[0]: (line[1], line[2]) for line in lines if len(line) == 4}, said + wrong

    def moved(self, name):
        new = self.new(name)
        self.older.shut()
        self.addCleanup(self.older.open_again)
        code, lines, said = self.move("move", to=name)
        self.assertEqual(code, 0, said)
        return new, lines, said

    def test_1_what_has_no_rule_stops_it(self):
        code, _, said = self.move("count", rules=OF_THE_IMAGE + "rules")
        self.assertEqual(code, 1, said)
        self.assertIn("misfit:kind:Note:none 4 ", said)
        self.assertIn("stop classes_without_a_rule", said)
        code, _, said = self.move("count", rules="/kept/rules-without-a-link")
        self.assertEqual(code, 1, said)
        self.assertIn("misfit:link_same_as:none 1 ", said)
        self.assertIn("stop classes_without_a_rule 1 ", said)

    def test_2_it_does_not_begin_while_somebody_can_come_in(self):
        self.new("open")
        code, _, said = self.move("move", to="open")
        self.assertEqual(code, 1)
        self.assertIn("stop older_door_open", said)

    def test_3_a_trial_leaves_the_new_one_shut(self):
        new, before = self.new("beside"), self.was.count()
        code, _, said = self.move("move", "--beside", to="beside")
        self.assertEqual(code, 0, said)
        self.assertEqual(new.one("SELECT has_database_privilege('core_app', current_database(), 'CONNECT')"), "f")
        self.assertEqual(self.was.count(), before, "the older one is only read")

    def test_4_an_earlier_text_told_in_two_ways_stops_it(self):
        change = "UPDATE fact SET body = %s WHERE node = '%s' AND source = 'core' AND body->>'op' = 'node.edit' AND body->>'rev' = '3'"
        self.was.machine(change % ("body || '{\"prev\": \"another\"}'", self.note))
        self.addCleanup(self.was.machine, change % ("body - 'prev'", self.note))
        code, _, said = self.move("count")
        self.assertEqual(code, 1)
        self.assertIn("earlier_text_told_twice_and_not_alike", said)

    def test_5_broken_off_it_begins_again(self):
        self.new("again")
        self.older.shut()
        self.addCleanup(self.older.open_again)
        name = self.server.another("broken")
        first = self.begin("move", to="again", name=name)
        for line in first.stdout:
            if line.startswith("same:link"): break                 # the tables are full, and nothing is made of them yet
        docker("kill", name)
        first.communicate(timeout=60)
        code, _, said = self.move("move", to="again")
        self.assertEqual(code, 0, said)
        code, _, said = self.move("move", to="again")
        self.assertEqual(code, 1, "a Brain that is in use is never emptied")
        self.assertIn("stop new_base_is_not_new_and_empty", said)

    def test_6_everything_is_there(self):
        new, lines, said = self.moved("whole")
        self.assertEqual(lines["people_who_come_in_as_before"], ("3", "2"), "Guy's address is none of those that were said")
        self.assertEqual(lines["keepers_who_come_in_as_before"], ("1", "1"))
        self.assertEqual(lines["long_ago:more"], ("0", "0"))
        self.assertRegex(said, r"\nBRAIN_IDS_FROM=[0-9a-f-]{36}\n$")
        for more in ("sees:more", "changes:more"): self.assertEqual(lines[more], ("0", "0"))
        self.assertEqual(new.one("SELECT has_database_privilege('core_app', current_database(), 'CONNECT')"), "t")
        self.assertEqual(new.one("SELECT to_regnamespace('move') IS NULL"), "t")
        texts = new.rows("SELECT before::jsonb->>'name', body ? 'prev' FROM fact WHERE node = %s AND body->>'op' = 'node.edit' ORDER BY id", self.note)
        self.assertEqual(texts, [["first", "f"], ["text 2", "f"], ["text 3", "f"]])
        for what, must, sql, *values in (
                ("an answer", "true", "SELECT answer->>'ok' FROM done WHERE account = %s AND request = 'r1'", ANN),
                ("a session, without its job", self.note, "SELECT open FROM session WHERE id = %s", SESSION),
                ("the last run, what it wrote, and when it began", "done 3 2026-12-01",
                 "SELECT concat_ws(' ', result->>'state', result->>'wrote', (began AT TIME ZONE 'UTC')::date) FROM run WHERE id = %s", RUN),
                ("the place in a service", '"p3"',
                 "SELECT value #>> '{}' FROM cursor WHERE what = 'outside' AND reader = %s AND source = %s AND node = %s",
                 self.robot, self.mapping, self.note),
                ("a place that was a number is one, and at the end of a list there is none", r'"20" "\"p3\"" null',
                 "SELECT string_agg(value::text, ' ' ORDER BY value::text COLLATE \"C\") FROM cursor WHERE what = 'outside' AND reader = %s", self.robot),
                ("the clock", "600 41",
                 "SELECT concat_ws(' ', value->'schedule'->>'every', value->>'slot') FROM cursor WHERE what = 'schedule' AND reader = %s", self.robot),
                ("the place among the changes", "1", "SELECT value->>'pos' FROM cursor WHERE what = 'changes' AND reader = %s", WORKER),
                ("a sign-in that ended", "1", "SELECT count(*) FROM pass WHERE key = encode(sha256('an ended sign-in'), 'hex') AND said IS NULL"),
                ("the erase that was asked for", "4070908800",
                 "SELECT extract(epoch FROM (body->>'until')::timestamptz)::bigint FROM fact WHERE node = %s AND body->>'op' = 'erase.asked'", BOB),
                ("a yes is used once", "1", "SELECT count(*) FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'consent.used'", BOB),
                ("what a Package made", "1", "SELECT count(*) FROM fact WHERE node = %s AND source = 'signin' AND body->>'kind' = 'declared'", self.note),
                ("what was ended", "1", "SELECT count(*) FROM node n JOIN fact f ON f.node = n.id AND f.id = n.ended WHERE n.kind = 'Note' AND f.body->>'op' = 'node.end'"),
                ("a Right on one Node is one in a closed Group made for it: the same one, until the same day, and whose it is keeps the Group", "2099 t 1",
                 "SELECT concat_ws(' ', extract(year FROM r.until), g.closed, (SELECT count(*) FROM link k WHERE k.dst = g.id AND k.kind = 4 AND k.src = n.owner)) "
                 "FROM link r JOIN node g ON g.id = r.dst JOIN link l ON l.dst = g.id AND l.kind = 7 JOIN node n ON n.id = l.src WHERE r.src = %s AND r.kind = 3 AND n.id = %s", BOB, self.robot),
                ("what lies in a Collection lies in its Group too", "Ann 4, Bob 2",
                 "SELECT string_agg(concat_ws(' ', core_json(w.body)->>'name', r.kind), ', ' ORDER BY r.kind DESC) FROM link l JOIN link r ON r.dst = l.dst AND r.kind IN (2, 3, 4) "
                 "JOIN node w ON w.id = r.src WHERE l.src = %s AND l.kind = 7", self.note),
                ("everybody has a closed Group for themselves, and what they made stands there", "t t",
                 "SELECT concat_ws(' ', g.closed, n.stands = core_group_of_their_own(n.owner)) FROM node n JOIN node g ON g.id = n.stands WHERE n.id = %s", self.note),
                ("two that are the same one stay tied, and both Facts say by whom", "190 %s 2" % ANN,
                 "SELECT concat_ws(' ', l.kind, l.by, (SELECT count(*) FROM fact f WHERE f.body->>'op' = 'link.add' AND f.body->>'kind' = '190' AND f.by = l.by)) "
                 "FROM link l JOIN node n ON n.id = l.src AND n.kind = 'Topic' WHERE l.kind = 190"),
                ("what kept another Node keeps it no longer, and both Facts say that it did", "0 2",
                 "SELECT concat_ws(' ', (SELECT count(*) FROM link WHERE src = %s AND kind = 7 AND dst = %s), (SELECT count(*) FROM fact WHERE source = 'core:moved' AND body->>'op' = 'link.add' AND body->>'kind' = '7'))",
                 self.robot, self.note),
                ("a Kind of an older version stays only read", "Slip true, Stamp false",
                 "SELECT string_agg(name || ' ' || read_only, ', ' ORDER BY name) FROM core_kinds_declared() WHERE name IN ('Slip', 'Stamp')"),
                ("what an agent at a job may not write, is decided and not written now", "decided:Stamp", "SELECT string_agg(key, ' ') FROM core_declared()"),
                ("one version is in force", "0.0.2", "SELECT string_agg(body->>'version', ' ') FROM core_installed() WHERE body->>'name' = 'Desk'"),
                ("what it has is listed as the next install reads it", "globaldeclaration:closed kind:Slip kind:Stamp record:desk/first",
                 "SELECT string_agg(o.value, ' ' ORDER BY o.value) FROM core_installed() i CROSS JOIN LATERAL jsonb_each_text(i.body->'owns') o WHERE i.body->>'name' = 'Desk'"),
                ("a Right stands in Groups alone", "0", "SELECT count(*) FROM link l JOIN node n ON n.id = l.dst AND n.kind <> 'Group' WHERE l.kind IN (2, 3, 4, 7)"),
                ("what a Package brought stands in «all», and has its name there", "t t",
                 "SELECT concat_ws(' ', bool_and(n.stands = core_all_group()), bool_and(n.id = core_brought_at(o.value, core_all_group())) FILTER (WHERE o.value = 'record:desk/first')) "
                 "FROM core_installed() i CROSS JOIN LATERAL jsonb_each_text(i.body->'owns') o JOIN node n ON n.id = o.key::uuid WHERE i.body->>'name' = 'Desk' AND n.kind IN ('Kind', 'Card')"),
                ("a service of one's own is a Connection, still theirs, and the Broker sees it", "Connection bearer 1, Connection example 1",
                 "SELECT string_agg(concat_ws(' ', n.kind, coalesce(core_json(n.body)->>'key_in', core_json(n.body)->>'provider'), (SELECT count(*) FROM link l "
                 "JOIN link s ON s.dst = l.dst AND s.src = n.id AND s.kind = 7 WHERE l.src = core_broker_account() AND l.kind = 2)), ', ' ORDER BY core_json(n.body) ? 'provider') "
                 "FROM node n WHERE n.owner = %s AND n.by = n.owner AND n.kind LIKE '%%Connection'", ANN),
                ("who signs in is a User and can come in, and somebody one deals with stays a Person", "Person Carl, a customer f, User Ann t, User Bob t, User Guy t, User Kim t, User Nobody t",
                 "SELECT string_agg(concat_ws(' ', n.kind, core_json(n.body)->>'name', core_is_person(n.id)::text::char), ', ' ORDER BY n.kind, core_json(n.body)->>'name') "
                 "FROM node n WHERE n.kind IN ('Person', 'User') AND core_json(n.body) ? 'name'"),
                ("what stays inside says so beside its text, and not in it", "for anybody f f, not for a Site t f",
                 "SELECT string_agg(concat_ws(' ', core_json(body)->>'name', inside_only, core_json(body) ? 'inside_only'), ', ' ORDER BY core_json(body)->>'name') FROM node WHERE kind = 'Article'"),
                ("the newest address a sign-in proved leads to its Account, and is told of it only where the text said it", "ann@example.test  t, guy@example.test guy@example.test t",
                 "SELECT string_agg(concat_ws(' ', said, coalesce(core_address_proved(who::uuid), ''), core_who_has(core_address_key(said)) = who::uuid), ', ' ORDER BY said) "
                 "FROM (VALUES ('ann@example.test', %s), ('guy@example.test', %s)) a(said, who)", ANN, GUY),
                ("what an Automation wrote lies in a closed Group of its own, and a person keeps that: whoever could change the Automation, else the Keepers of the Brain", "Group keeps, User Ann",
                 "SELECT string_agg(concat_ws(' ', k.kind, CASE WHEN k.id = %s THEN 'Ann' WHEN EXISTS (SELECT 1 FROM link l WHERE l.src = k.id AND l.dst = core_all_group() AND l.kind = 4) THEN 'keeps' END), ', ' ORDER BY k.kind) "
                 "FROM node n JOIN node g ON g.id = n.stands AND g.closed JOIN link l ON l.dst = g.id AND l.kind = 4 JOIN node k ON k.id = l.src WHERE core_json(n.body)->>'name' = 'by a machine'", ANN),
                ("an address that was only typed is not proved, whatever its person wrote", "t t",
                 "SELECT concat_ws(' ', core_address_proved(%s) IS NULL, core_who_has(core_address_key('bob@example.test')) IS NULL)", BOB),
                ("the older Node with the address is seen by nobody, and an erase of its person takes it", "t t t",
                 "SELECT concat_ws(' ', owner = %s, stands IS NULL, id = ANY (core_what_goes(%s, ARRAY[id]))) FROM node WHERE kind = 'PersonIdentity' AND owner NOT IN (%s, %s)", ANN, ANN, GUY, KIM),
                ("what was only typed is not the Brain's word", "0 6",
                 "SELECT concat_ws(' ', count(*) FILTER (WHERE source IN ('setting', 'switch', 'turn', 'signin')), count(*) FILTER (WHERE source = 'core:moved' AND NOT body ? 'op')) FROM fact WHERE node = %s", BOB),
                ("what only calls itself a User has no Right in «all»", "t", "SELECT core_is_guest(id) FROM node WHERE kind = 'User' AND core_json(body)->>'name' = 'Nobody'"),
                ("no program is let in: what calls itself one has ended, and has a Right only in its own Group", "t 1 0",
                 "SELECT concat_ws(' ', n.ended IS NOT NULL, (SELECT count(*) FROM link l WHERE l.src = n.id AND l.kind IN (2, 3, 4)), (SELECT count(*) FROM pass WHERE said ? 'program')) FROM node n WHERE n.kind = 'Program'"),
                ("who was marked as from outside is a guest in a closed Group of their own, and the mark is gone", "t t f, and Ann f",
                 "SELECT concat_ws(' ', core_is_guest(n.id), g.closed, core_json(n.body) ? 'from_outside') || ', and Ann ' || core_is_guest(%s)::text::char FROM node n JOIN node g ON g.id = n.stands WHERE n.id = %s", ANN, GUY),
                ("planned by a calendar: it ends, but not where somebody wrote on it", "planned, and nobody touched it: true, planned, with a goal: false",
                 "SELECT string_agg(core_json(body)->>'title' || ': ' || (ended IS NOT NULL), ', ' ORDER BY core_json(body)->>'title') FROM node WHERE kind = 'Meeting'"),
                ("a Kind with another name", "1", "SELECT count(*) FROM node WHERE kind = 'ArticleSection'"),
                ("a job somebody was at waits again, and says when it was asked for", "waiting with care t",
                 "SELECT concat_ws(' ', b->>'stage', b->>'how', (b->>'asked_at')::timestamptz <= now()) FROM (SELECT core_json(body) AS b FROM node WHERE kind = 'AgentJob') x"),
                ("what was asked for with it stands in a Node beside it, in the same Group, and nobody has said yes", "Look it up with care t t t",
                 "SELECT concat_ws(' ', core_json(q.body)->>'title', core_json(q.body)->>'how', q.stands = j.stands, q.owner = j.owner, "
                 "NOT EXISTS (SELECT 1 FROM cursor c WHERE c.reader = j.id AND c.value ? 'asked')) FROM node j JOIN node q ON q.id::text = core_json(j.body)->>'asked' WHERE j.kind = 'AgentJob' AND q.kind = 'JobAsked'"),
                ("where something was learned is found by the word of now", "https://example.test/a",
                 "SELECT body->>'source' FROM fact WHERE node = %s AND body->>'kind' = 'learned' AND NOT body ? 'learned_from'", self.note),
                ("two older Packages with one new name are one, and it has what both had", "CRM: kind:Company kind:Deal",
                 "SELECT string_agg(said, ', ') FROM (SELECT i.body->>'name' || ': ' || (SELECT string_agg(o.value, ' ' ORDER BY o.value) FROM jsonb_each_text(i.body->'owns') o) AS said "
                 "FROM core_installed() i WHERE NOT i.gone AND i.body->>'name' IN ('CRM', 'People', 'Sales')) x"),
                ("the text before is kept, and signed by who wrote it", "Section " + ANN,
                 "SELECT concat_ws(' ', f.before::jsonb->>'kind', f.by) FROM fact f JOIN node n ON n.id = f.node WHERE n.kind = 'ArticleSection' AND f.body->>'op' = 'node.edit'"),
                ("the three of every Brain", "Account Account Group", "SELECT string_agg(kind, ' ' ORDER BY kind) FROM node WHERE id IN (core_all_group(), %s, %s)", WORKER, BROKER),
                ("no Automation runs before the Packages are installed", "false", "SELECT core_setting('worker_on')"),
                ("«all» is kept by a Group, and everybody who was there sees in it, as the Broker does", "Account 2, Group 4, User 2",
                 "SELECT string_agg(DISTINCT concat_ws(' ', n.kind, l.kind), ', ') FROM link l JOIN node n ON n.id = l.src WHERE l.dst = core_all_group() AND l.kind IN (2, 3, 4)")):
            with self.subTest(what): self.assertEqual(new.one(sql, *values), str(must))

        with self.subTest("what is written next is the newest"):
            top = int(new.one("SELECT max(id) FROM fact"))
            new.rows("INSERT INTO fact (node, body, source) VALUES (%s, '{\"text\": \"after\"}', 'made-up')", self.note,
                     first="SET LOCAL ROLE core_app; SELECT core_act_as(account => '%s', through => 'browser') \\g /dev/null\n" % ANN)
            self.assertGreater(int(new.one("SELECT max(id) FROM fact WHERE body->>'text' = 'after'")), top)

    def test_7_one_node_more_stops_it(self):
        new, lines, _ = self.moved("sight")
        older, asked = lines["sight:nodes"]
        self.assertGreaterEqual(int(older), int(asked))
        self.assertEqual(self.was.one("SELECT count(*) FROM node"), older)
        self.assertEqual(new.one("SELECT count(*) FROM node n WHERE n.id NOT IN (%s, %s) AND NOT EXISTS (SELECT 1 FROM fact f WHERE f.node = n.id AND f.source = 'moved' AND f.body->>'rev' = '1')", WORKER, BROKER), asked)
        new.rows("INSERT INTO link (src, dst, kind, by) SELECT %s, n.stands, 2, n.owner FROM node n WHERE n.id = %s", BOB, self.was.one("SELECT id FROM node WHERE b2_json(body)->>'name' = 'for anybody'"),
                 first="SET LOCAL session_replication_role = replica;\n")
        code, lines, said = self.move("same-sight", to="sight")
        self.assertEqual(code, 1, said)
        self.assertNotEqual(lines.get("sees:more", ("", "0"))[1], "0", said)
        self.assertIn("stop more_than_before", said)

    def test_7_a_guest_among_the_keepers_stops_it(self):
        """Guy has a budget: the older Brain let them in as one of those it is open to. Who keeps it there acts as a Keeper only if they were named for it."""
        self.was.by(self.was.one("SELECT id FROM core_operator_id"), "SELECT id FROM core_node_key(%s, %s)", "node-budget:" + GUY, J({"kind": "Budget", "of": GUY}))
        self.was.keeps(GUY)
        self.addCleanup(self.was.machine, "DELETE FROM link WHERE src = %s AND dst = core_operator_group()", GUY)
        self.new("guest")
        self.older.shut()
        self.addCleanup(self.older.open_again)
        code, _, said = self.move("move", to="guest")
        self.assertEqual(code, 1, said)
        self.assertIn("take them out of that Group in the older Brain", said)
        self.assertIn("stop keepers_who_could_not_act_as_one 1 ", said)

    def test_8_who_asked_to_be_erased_is_erased_by_the_new_one(self):
        """Their day is past, and the queue of the older Brain has nothing of it."""
        self.was.rows("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", GUY, J({"kind": "delete-start", "hash": "b" * 64, "due": 1700000000}),
                      first="SET LOCAL session_replication_role = replica; SELECT set_config('core.caller', '%s', true) \\g /dev/null\n" % GUY)
        self.addCleanup(self.was.machine, "DELETE FROM fact WHERE node = %s AND body->>'kind' = 'delete-start'", GUY)
        code, _, said = self.move("count")
        self.assertEqual(code, 1, said)
        self.assertIn("misfit:erase_due_the_older_brain_does_not_know:none 1 ", said)
        with open(os.path.join(self.server.folder, "rules"), "a") as f: f.write("erase_due_the_older_brain_does_not_know as_asked 1\n")
        new, _, _ = self.moved("erased")
        others = """SELECT count(*), md5(string_agg(concat_ws(' ', n.id, n.body, n.stands, n.ended), '|' ORDER BY n.id)), (SELECT md5(string_agg(concat_ws(' ', l.src, l.dst, l.kind, l.until), '|' ORDER BY l.src, l.dst, l.kind)) FROM link l
                     WHERE NOT EXISTS (SELECT 1 FROM node o WHERE o.id IN (l.src, l.dst) AND %s IN (o.id, o.owner))) FROM node n WHERE %s NOT IN (n.id, n.owner)"""
        before = new.rows(others, GUY, GUY)
        self.assertEqual(new.rows("SELECT account FROM core_erases_due(10)", first="SELECT core_act_as(account => '%s', through => 'worker') \\g /dev/null\n" % WORKER), [[GUY]])
        for step in ("stop_first(true)", "erase_begin()", "erase_words(1000)", "erase_piece(1000)", "erase_piece(1000)", "erase_self()"):
            new.rows("SELECT core_" + step, first="SELECT core_act_as(account => '%s', through => 'erase') \\g /dev/null\n" % GUY)
        self.assertEqual(new.rows("SELECT core_json(body)->>'kind', core_erased(id) FROM node WHERE id = %s", GUY), [["Erased", "t"]])
        self.assertEqual(new.one("SELECT count(*) FROM fact f WHERE f.body::text ILIKE '%%guy@example.test%%' OR f.before ILIKE '%%guy@example.test%%'"), "0")
        self.assertEqual(new.rows(others, GUY, GUY), before, "everybody else has all of theirs")

    def test_9_a_server_that_never_held_a_brain_gets_one(self):
        """Nobody is core_owner there before the move. That it stops afterwards, for the older Brain is not there, shows how far it came, and how it says so."""
        with Server(what="first") as server:
            server.new_database("new")
            code, _, said = self.move("move", "--beside", to="new", server=server)
            self.assertEqual(code, 1, said)
            self.assertIn("stop older_does_not_answer", said)
            self.assertEqual(Database(server, "new").one("SELECT count(*) FROM node"), "3")


if __name__ == "__main__": unittest.main()
