"""The stand-in database keeps the contract database: each call is answered as the example says, after what the example says was done before it."""

import json
import unittest

from shared.contracts import examples
from shared.stand.database import Refused, StandInDatabase
from shared.stand.database.names import with_ids, with_names
from shared.stand.database.stand_in import takes
from shared.stand.people import id_of

SAID_OF_WHO_ACTS = ("through", "fresh", "only_look", "at_group", "site")


def ask(asks):
    """As core/api asks it: who acts is said first, then the function is called by names."""
    database = StandInDatabase()
    database.before = [{name: value for name, value in one.items() if value is not None and value is not False} for one in asks.get("first", [])]
    said = with_ids(asks["with"], database.names)
    with database.connection(10) as base, base.transaction():
        if "through" in asks:
            who = {"account": "$" + asks["as"] if asks.get("as") else None, **{name: asks[name] for name in SAID_OF_WHO_ACTS if name in asks}}
            base.execute("SELECT core_act_as(%s)" % ", ".join("%s => %%s" % name for name in who), tuple(with_ids(who, database.names).values()))
        kinds = takes(asks["calls"])
        values = [json.dumps(value) if kinds[name] in ("json", "jsonb") and value is not None else value for name, value in said.items()]
        question = "SELECT * FROM %s(%s)" % (asks["calls"], ", ".join('"%s" => %%s' % name for name in said))
        try: rows = base.execute(question, values).fetchall()
        except Refused as no:
            said = {"refuses": no.sqlstate, "constraint": no.constraint, "detail": _read(no.detail)}
            return {name: value for name, value in said.items() if value is not None}
    return {"rows": [with_names(_as_said(row, asks["calls"]), database.names) for row in rows]}


def _as_said(row, function): return row[0] if row._fields == (function,) else row._asdict()


def _read(detail):
    try: return json.loads(detail)
    except (TypeError, ValueError): return detail


class Contract(unittest.TestCase):
    def test_contract_database(self): examples.run("database", "double", ask, "call")

    def test_what_nobody_wrote_down_stops_the_test(self):
        with StandInDatabase().connection(10) as base:
            base.execute("SELECT core_act_as(account => %s, through => %s)", (id_of("Fay"), "browser"))
            with self.assertRaises(AssertionError): base.execute("SELECT core_caller()")


class Reads(unittest.TestCase):
    """As core/api writes its questions, more than a call with all its arguments handed in."""

    def ask(self, question, *values, **told):
        """-> (its rows, what the function or the table was asked each time)"""
        database = StandInDatabase(**told)
        with database.connection(10) as base: rows = base.execute(question, values).fetchall()
        return [tuple(row) for row in rows], [asked for name in told for asked in database.was_asked(name)]

    def test_what_is_written_into_the_question(self):
        asked = self.ask("SELECT core_spend('account_nodes', %s)", 2, core_spend=[None])
        self.assertEqual(asked, ([(None,)], [{"what": "account_nodes", "how_much": 2}]))
        _, [asked] = self.ask("SELECT rev FROM core_read_nodes(ARRAY[%s]::uuid[], '{\"body\": true}')", "a", core_read_nodes=[])
        self.assertEqual(asked, {"ids": ["a"], "wants": {"body": True}})

    def test_of_several_the_first_that_says_something(self):
        question = "SELECT core_login_ended(%s, %s) OR core_login_ended(%s, %s)"
        rows, asked = self.ask(question, "a", 1, "b", 2, core_login_ended=lambda key, account: [key == "b"])
        self.assertEqual((rows, len(asked)), ([(True,)], 2))

    def test_a_table_is_read_and_written_only_as_the_contract_lets(self):
        self.assertEqual(self.ask("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s) RETURNING id", "a", {}, "person", insert_fact=[(5,)]), ([(5,)], [("a", {}, "person")]))
        with self.assertRaises(AssertionError): self.ask("UPDATE fact SET body = %s", {}, update_fact=[])

    def test_a_write_that_fails_leaves_what_was_kept(self):
        database = StandInDatabase()
        with database.connection(10) as base, self.assertRaises(ValueError), base.transaction():
            database.kept["a"] = 1
            raise ValueError
        self.assertEqual(database.kept, {})


if __name__ == "__main__": unittest.main()
