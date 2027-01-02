"""What the contract says of the database holds on this side: it is asked in this way, and each of its answers is taken, a no as a refusal in words."""

import contextlib
import json
import re
import types
import unittest

from core.api.request import outside, transaction
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal
from core.api.request.tests.test_refusal import FromDatabase, answer
from shared.contracts import examples


class StandInConnection:
    """Puts together again what was asked, sends it, and answers as shared/postgres would."""

    def __init__(self, send, first): self.send, self.asked = send, {"as": None, **first}

    @contextlib.contextmanager
    def connection(self, seconds): yield self

    @contextlib.contextmanager
    def transaction(self): yield

    def execute(self, sql, values):
        if sql == transaction.BEGIN:
            who = Caller(*values[:len(Caller._fields)])
            told = {"through": who.through, "at_group": who.group, "fresh": who.fresh, "only_look": who.only_look, "site": who.site}
            self.asked |= {"as": who.account} | {name: value for name, value in told.items() if value}
            return types.SimpleNamespace(fetchall=list)
        said = self.send({**self.asked, "calls": re.search(r"core_\w+", sql)[0], "with": dict(zip(re.findall(r"(\w+) => %s", sql), values))})
        if "refuses" in said: raise FromDatabase(said["refuses"], constraint=said.get("constraint"), detail=_as_text(said.get("detail")))
        return types.SimpleNamespace(fetchall=lambda: said["rows"])


def _as_text(detail): return json.dumps(detail) if isinstance(detail, dict) else detail


def do(asks, send):
    connection = StandInConnection(send, {"first": asks["first"]} if "first" in asks else {})
    outside.use(outside.Outside(database=connection))
    question = "SELECT * FROM %s(%s)" % (asks["calls"], ", ".join('%s => %%s' % name for name in asks["with"]))
    try:
        if "through" not in asks: return transaction.Base(connection).execute(question, tuple(asks["with"].values()))      # nobody said who acts
        caller = Caller(asks["as"], asks["through"], group=asks.get("at_group"), fresh=asks.get("fresh", False), only_look=asks.get("only_look", False), site=asks.get("site"))
        with transaction.as_caller(caller) as base: return base.execute(question, tuple(asks["with"].values()))
    except Refusal as no:
        if no.status == 500: raise


class Contract(unittest.TestCase):
    def test_every_answer_is_taken(self): examples.ask("database", "core/api/request", do, "call")

    def test_every_code_has_words(self):
        """Also those without an example, which come only when two write at once. 25001 is a fault of our own code, so it is told as one."""
        codes = json.loads((examples.HERE / "database" / "api_may.json").read_text(encoding="utf-8"))["codes"]
        self.assertEqual([code for code in codes if answer(code)[0] == 500], ["25001"])


if __name__ == "__main__": unittest.main()
