"""Somebody without any Right calls every function the API may call, and looks into every table: past the API, as if it had forgotten to ask.

Each is called with Anna's Node and once more with one that never was, and taken back. A stranger must not see the difference, and nothing of hers may come.
Which arguments a function takes, the database itself says, so one that is added tomorrow is tried tomorrow."""

import json
import re
import unittest
import uuid

from shared import postgres
from shared.stand import people
from shared.stand.database import fresh

SECRET, NAME = "The heron stands on Tuesday", "herons:tuesday"
NOWHERE, NO_NAME = str(uuid.UUID(int=0xdead)), "nothing:here"              # of as many words as hers, for some functions only count and number those
# (name, signature, types of the arguments) of all that core_app may call
FUNCTIONS = """SELECT p.proname, p.oid::regprocedure::text,
    ARRAY(SELECT format_type(t.type, NULL) FROM unnest(p.proargtypes) WITH ORDINALITY t(type, nth) ORDER BY t.nth)
  FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.proname ~ '^core_' AND p.prorettype <> 'trigger'::regtype
   AND has_function_privilege('core_app', p.oid, 'EXECUTE') ORDER BY 2"""
TABLES = "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p', 'v', 'm') ORDER BY 1"
WAYS = ("browser", "machine", "nobody")                 # who acts is said honestly by the API; these are the ways a stranger comes
SAYS_WHO_ACTS = "core_act_as"                           # called before each of the others. That it is said once and not again its own examples try


class AtTheDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = fresh("stranger")
        with cls.base.as_caller(people.id_of("Anna")) as write:
            [(cls.node,)] = write.execute("SELECT id::text FROM core_make_at(%s, %s)", (NAME, json.dumps({"kind": "Note", "title": SECRET, "text": SECRET}))).fetchall()
        cls.functions = [one for one in cls.base.owner.execute(FUNCTIONS).fetchall() if one[0] != SAYS_WHO_ACTS]
        if len(cls.functions) < 100: raise AssertionError("only %d functions were found" % len(cls.functions))

    def test_every_function(self):
        for name, signature, types in self.functions:
            for way in WAYS:
                with self.subTest(signature, way=way):
                    hers, none = (self.called(way, name, types, *what) for what in ((self.node, NAME), (NOWHERE, NO_NAME)))
                    self.assertEqual(hers, none)
                    self.assertFalse(hers[0] != "42501" and hers[0].startswith("42"), "it was called wrongly: %s" % hers[0])

    def test_every_table(self):
        for [table] in self.base.owner.execute(TABLES).fetchall():
            look = "SELECT count(*) FROM {t} WHERE {t}::text LIKE '%{hers}%' OR {t}::text LIKE '%{node}%'".format(t=postgres.name(table), hers=SECRET, node=self.node)
            for way in WAYS:
                with self.subTest(table, way=way): self.assertIn(self.asked(way, look), (("42501",), [(0,)]))

    def test_who_does_not_say_who_they_are_reads_nothing(self):
        for table in ("node", "link", "fact"):
            with self.subTest(table):
                try:
                    with self.base.as_nobody_said() as write: rows = write.execute("SELECT count(*) FROM " + table).fetchone()
                except postgres.Error as no: self.assertEqual(no.sqlstate, "VX007")          # core/sql/nodes/README.md: nothing was said
                else: self.assertEqual(rows, (0,))

    def test_anna_herself_is_answered(self):
        with self.base.as_caller(people.id_of("Anna")) as write:
            self.assertEqual(write.execute("SELECT core_json(body)->>'text' FROM node WHERE id = %s", (self.node,)).fetchall(), [(SECRET,)])
        self.assertEqual(self.base.owner.execute("SELECT rev FROM node WHERE id = %s", (self.node,)).fetchone(), (1,))

    def called(self, way, name, types, node, key):
        """The rows, or the code of the refusal. What differs from one answer to the next is taken out."""
        given = ", ".join("%s::%s" % (postgres.literal(value_of(type, node, key)), type) for type in types)
        return self.asked(way, "SELECT r::text FROM %s(%s) r LIMIT 100" % (name, given), (node, key))

    def asked(self, way, statement, said=()):
        account = None if way == "nobody" else people.id_of("Eve")
        try:
            with self.base.as_caller(account, through=way) as write:
                rows = write.execute(statement).fetchall()
                write.execute("ROLLBACK")
        except postgres.Error as no:
            self.assertNotIn(SECRET, str(no))
            return (no.sqlstate,)
        text = json.dumps(rows, default=str)
        self.assertNotIn(SECRET, text)
        if self.node not in said: self.assertNotIn(self.node, text)
        return rows if not said else (re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{32,}|-?\d[\d:.T+ -]+|" + "|".join((NAME, NO_NAME)), "?", text),)


def value_of(type, node, key):
    """An argument of this type that points at the Node, as well as that type can."""
    if type.endswith("[]"): return "{%s}" % value_of(type[:-2], node, key)
    return {"uuid": node, "text": key, "jsonb": json.dumps({"id": node, "node": node, "src": node, "dst": node, "key": key, "kind": "Note"}),
            "json": json.dumps([{"id": node, "name": key}]), "boolean": "true", "timestamp with time zone": "2099-01-01T00:00:00Z", "date": "2099-01-01"}.get(type, "1")


if __name__ == "__main__": unittest.main()
