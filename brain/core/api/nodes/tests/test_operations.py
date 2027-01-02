"""Nobody writes over what somebody else wrote meanwhile."""

import json
import unittest

from core.api.nodes.form import Line
from core.api.nodes.tests.stand_in import ANNA, use
from core.api.nodes.write import Made, write
from core.api.request.forms import BROKER, Caller
from core.api.request.refusal import Refusal

NOTE = "00000000-0000-0000-0000-0000000000b1"
GRANT = "00000000-0000-0000-0000-0000000000c1"
EDIT = [{"op": "edit", "id": NOTE, "rev": 1, "change": {"fields": {"text": "milk"}}}]


def read(rev, text): return Line(NOTE, "Note", rev, ANNA.account, ANNA.account, None, None, True, True, False, len(text), False, None, text, None, None, None)


class StaleWrite(unittest.TestCase):
    def refused(self, database):
        with self.assertRaises(Refusal) as said:
            write(ANNA, EDIT, request="request-1")
        self.assertEqual((said.exception.status, said.exception.why), (409, "changed"))
        self.assertEqual(database.kept, {})

    def test_the_mark_alone_leaves_the_text(self):
        given = []
        use(core_read_nodes=[read(1, '{"kind": "Note"}')], update_node=lambda *values: given.append(values) or [(2,)], core_mark_misses=[(3,)])
        said = write(ANNA, [{"op": "edit", "id": NOTE, "rev": 1, "inside_only": True}])
        self.assertEqual(said["results"], [{"id": NOTE, "rev": 2, "not_reached": 3}])
        self.assertEqual(given, [('{"kind": "Note"}', True, 2, NOTE)])

    def test_an_older_version_is_not_written(self):
        database = use(core_read_nodes=[read(2, '{"kind": "Note", "text": "bread"}')])
        self.refused(database)
        self.assertEqual(database.times("update_node"), 0)

    def test_somebody_was_quicker_by_a_moment(self):
        """Between the reading and the writing: there the database compares once more."""
        def update(*_):
            raise Refusal(409, "changed")
        self.refused(use(core_read_nodes=[read(1, '{"kind": "Note", "text": "bread"}')], update_node=update))


class WhereItStands(unittest.TestCase):
    LIST, OWN, TEAM = ("00000000-0000-0000-0000-0000000000%s" % end for end in ("d1", "d2", "d3"))

    def made(self, ops):
        """-> what the database was given to make each Node with."""
        given = []
        use(core_make_at=lambda **made: given.append(made) or [(NOTE, 1, True)], core_own_collection=[self.OWN],
            core_group_of_collections=lambda collections: [self.TEAM] if collections == [self.OWN] else self.fail(collections), insert_link=[(5,)], core_find=[(None, None)])
        write(ANNA, ops)
        return given

    def test_in_the_group_of_the_collection_it_is_made_into(self):
        """Of one that each Group has for itself, in that of my Group's own. The link may stand anywhere behind in the same write."""
        make, file = {"op": "make", "as": "it", "body": {"kind": "Note"}}, {"op": "link", "src": "$it", "dst": self.LIST, "kind": "in"}
        self.assertEqual([made["beside"] for made in self.made([make, {"op": "make", "body": {"kind": "Note"}}, file])], [self.TEAM, None])

    def test_the_collection_is_there_before(self):
        with self.assertRaises(Refusal) as said:
            self.made([{"op": "make", "as": "it", "body": {"kind": "Note"}}, {"op": "make", "as": "list", "body": {"kind": "Collection"}}, {"op": "link", "src": "$it", "dst": "$list", "kind": "in"}])
        self.assertEqual(said.exception.status, 400)

    def test_a_request_does_not_say_it(self):
        with self.assertRaises(Refusal) as said: self.made([{"op": "make", "body": {"kind": "Note"}, "filed_in": [self.LIST]}])
        self.assertEqual(said.exception.status, 400)


class NamedInAText(unittest.TestCase):
    def written(self, **fields):
        """-> the text of the second Node, where the first one is `$n0`."""
        given = []
        use(core_make_at=lambda **made: given.append(json.loads(made["body"])) or [(NOTE, 1, True)])
        write(ANNA, [{"op": "make", "as": "n0", "body": {"kind": "Note"}}, {"op": "make", "body": {"kind": "Note", **fields}}])
        return given[1]

    def test_a_step_names_what_the_same_write_made(self):
        """A job names what was asked for. With the name in place of the id nobody finds it, and no agent can do the job."""
        name = Made("$n0")
        self.assertEqual(self.written(asked=name, all=[name], more={"of": name}), {"kind": "Note", "asked": NOTE, "all": [NOTE], "more": {"of": NOTE}})

    def test_what_somebody_types_stays_a_text(self):
        self.assertEqual(self.written(text="$n0", all=["$n0"]), {"kind": "Note", "text": "$n0", "all": ["$n0"]})


class TooDeep(unittest.TestCase):
    def test_nothing_is_kept_that_no_answer_could_show(self):
        """Kept once, it would break every list it stands in, for all who see it."""
        deep = {"kind": "Note", "text": json.loads("[" * 5000 + "]" * 5000)}
        for op in ({"op": "make", "body": deep}, {"op": "make", "body": json.dumps(deep)}, {"op": "add_fact", "node": NOTE, "body": deep, "source": "person"}):
            database = use()
            with self.subTest(op["op"]), self.assertRaises(Refusal) as said: write(ANNA, [op])
            self.assertEqual((said.exception.status, said.exception.why, database.kept), (400, "invalid", {}))


class Grants(unittest.TestCase):
    def test_the_broker_says_that_it_stands(self):
        """It sees the Grant and may not change it. Whether it may say this, the guard of the table decides, and nobody before it."""
        use(core_access=[{"id": GRANT, "may_change": False, "may_share": False}], insert_fact=[(7,)])
        said = write(Caller(BROKER, "connection", acts_for=ANNA.account, grant=GRANT),
                     [{"op": "add_fact", "node": GRANT, "body": {"kind": "grant", "state": "active"}, "source": "broker:calendar"}])
        self.assertEqual(said, {"results": [{"id": 7, "node": GRANT}]})


if __name__ == "__main__":
    unittest.main()
