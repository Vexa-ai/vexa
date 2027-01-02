"""What would lose data or stop people: a value that comes back otherwise, a write half kept, a question that cannot be cut off, a connection that stays broken."""

import threading
import time
import unittest
from datetime import datetime, timedelta, timezone

from shared import postgres
from shared.stand.database import fresh

BODY = {"text": "it's \\ \"so\", {a,b} NULL %s €\n\t", "none": None, "deep": [1, 2.5, {"a": [True]}], "large": "x" * 1_000_000}
TIME = datetime(2026, 3, 1, 9, 30, 0, 120, timezone(timedelta(hours=5, minutes=30)))
AS = [("text", "it's \\ \"so\" €"), ("text", ""), ("text", None), ("bigint", 1 << 62), ("bigint", -40_000), ("float8", 0.1), ("boolean", False), ("jsonb", BODY),
      ("timestamptz", TIME), ("bytea", b"\0\1\\x"), ("text[]", ["a,b", "", "NULL", None, "{\"\\}", "é"]), ("text[]", []), ("int[]", [1, None, 70_000]), ("jsonb[]", [{"a": "\"\\"}])]


class Driver(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.name = fresh("driver", up_to="create").name

    def setUp(self): self.base = self.enterContext(postgres.connect(dbname=self.name, keeps=True))
    def ask(self, sql, *given): return self.base.execute(sql, given).fetchone()[0]

    def code(self, sql, *given):
        with self.assertRaises(postgres.Error) as no: self.base.execute(sql, given)
        return no.exception.sqlstate

    def test_a_value_comes_back_as_it_went(self):
        for type, value in AS:
            for _ in range(2): self.assertEqual(self.ask("SELECT %s::" + type, value), value, type)

    def test_what_would_be_cut_short_is_refused(self):
        for text in ("before\0after", "\ud800"): self.assertEqual((self.code("SELECT %s::text", text), self.code("SELECT %s::text[]", [text])), ("22021", "22021"))

    def test_all_is_kept_or_nothing(self):
        self.base.execute("CREATE TEMP TABLE kept (n int UNIQUE)")
        with self.assertRaises(postgres.Error), self.base.transaction():
            for _ in range(2): self.base.execute("INSERT INTO kept VALUES (1)")
        with self.assertRaises(postgres.Error), self.base.transaction():
            self.base.execute("INSERT INTO kept VALUES (2)")
            with self.base.transaction(): pass
        self.assertEqual((self.ask("SELECT count(*) FROM kept"), self.base.idle()), (0, True))
        with self.base.transaction(): self.base.execute("INSERT INTO kept VALUES (1)")
        self.assertEqual(self.ask("SELECT count(*) FROM kept"), 1)

    def test_a_question_is_cut_off_and_the_connection_goes_on(self):
        threading.Timer(0.3, self.base.cancel).start()
        began = time.monotonic()
        self.assertEqual(self.code("SELECT pg_sleep(20)"), "57014")
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(self.ask("SELECT 1"), 1)

    def test_a_table_that_changed_is_planned_anew(self):
        self.base.execute("CREATE TEMP TABLE changed AS SELECT 1 AS a")
        self.base.execute("SELECT * FROM changed")
        self.base.execute("ALTER TABLE changed ADD b int DEFAULT 2")
        self.assertEqual(self.code("SELECT * FROM changed"), "0A000")
        self.assertEqual(tuple(self.base.execute("SELECT * FROM changed").fetchone()), (1, 2))

    def test_more_questions_than_are_kept(self):
        for turn in range(2):
            for number in range(130): self.assertEqual(self.ask("SELECT %d + %%s::int" % number, turn), number + turn)

    def test_a_connection_that_broke_says_so(self):
        with postgres.connect(dbname=self.name) as other: other.execute("SELECT pg_terminate_backend(%s)", (self.ask("SELECT pg_backend_pid()"),))
        self.code("SELECT 1")
        with self.assertRaises(postgres.NoConnection), self.base.transaction(): pass
        self.assertFalse(self.base.idle())


if __name__ == "__main__": unittest.main()
