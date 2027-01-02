"""A stand-in for the database, by which core/api is tried without PostgreSQL. It answers what stands in the examples of shared/contracts/database, and what a
test told it. A call that neither knows stops the test."""

import contextlib
import copy
import json
import re
from collections import namedtuple
from types import SimpleNamespace
from typing import Any

from shared import postgres
from shared.contracts import examples
from shared.stand.database.names import names, with_ids, with_names

MAY = json.loads((examples.HERE / "database" / "api_may.json").read_text(encoding="utf-8"))
FUNCTIONS, TABLES = MAY["functions"], MAY["tables"]
CALL = re.compile(r"\b(core_\w+)\(((?:[^()]|\([^()]*\))*)\)(?:::\w+)?(?: AS (\w+))?")
TABLE = re.compile(r"\b(?:(INSERT) INTO|(UPDATE)|FROM|JOIN) (%s)\b" % "|".join(TABLES))
OF_POSTGRES = re.compile(r"SELECT (?:set_config|pg_advisory_xact_lock)\(|SET CONSTRAINTS ")       # how long to wait, and for whom: nothing is answered
OF_WHO_ACTS = {"account": "as", "through": "through", "at_group": "at_group", "fresh": "fresh", "only_look": "only_look", "site": "site"}


class Refused(postgres.Error):
    """As one of our own functions refuses."""

    def __init__(self, code, constraint=None, detail=None, says="refused"):
        super().__init__(says, code, detail=detail if isinstance(detail, str) or detail is None else json.dumps(detail), constraint=constraint, function="exec_stmt_raise")


class StandInDatabase:
    """The form of `database` in core/api/request/outside.py. told: {function: rows, or a function of its arguments that gives rows or raises Refused}; it
    comes before the examples. One that keeps something is a class made from this one, and has a method for each function it answers. A statement on a table
    is told in the same way, as `insert_link`, `update_node` or `select_fact`, and is given its values in their order.
    `.asked` keeps each call: (function, arguments, who acted). `.acted`: what was said of who acts, once for each write. `.before`: what was done here, in
    the form of `first` of the examples; a test may add to it. `.kept` is the test's own: a write that fails leaves it as it was."""

    def __init__(self, **told):
        self.told, self.asked, self.acted, self.names, self.before, self.writing = told, [], [], names(), [], False
        self.kept: Any = {}

    @contextlib.contextmanager
    def connection(self, seconds): yield Connection(self)

    def own_connection(self): return Connection(self)

    def was_asked(self, function):
        """What it was asked each time: {name: value}; of a statement on a table, its values."""
        return [arguments for name, arguments, _ in self.asked if name == function]

    def says(self, function): return self.told[function] if function in self.told else getattr(self, function, None)

    def answer(self, function, arguments, who):
        self.asked.append((function, arguments, who))
        if (told := self.says(function)) is not None: return told(**arguments) if callable(told) else told
        asks = {**who, "calls": function, "with": with_names(arguments, self.names)}
        said = self._example(asks)
        if said is None: raise AssertionError("neither the examples of the database nor this test say what is answered to %s" % json.dumps(asks)[:400])
        self.before.append(asks)
        said = with_ids(said, self.names)
        if "refuses" in said: raise Refused(said["refuses"], said.get("constraint"), said.get("detail"))
        return said["rows"]

    def answer_of_table(self, statement, values, who):
        """No example has one: what stands in a table, a test says."""
        self.asked.append((statement, values, who))
        if (told := self.says(statement)) is None: raise AssertionError("this test does not say what is answered to %s %s" % (statement, values))
        return told(*values) if callable(told) else told

    def _example(self, asks):
        """Of those that ask this, the one that needs most of what was done here before."""
        fit = []
        for one in examples.of("database", "call"):
            if not one.taken: continue
            asked = _without_nothing(one.value["asks"])
            first = asked.pop("first", [])
            done = all(any(examples.same(_without_nothing(call), earlier) for earlier in self.before) for call in first)
            if done and examples.same(asked, asks): fit.append((len(first), one.value["answers"]))
        return max(fit, key=lambda found: found[0])[1] if fit else None


class Connection:
    """As much of a connection of shared/postgres as core/api uses."""

    def __init__(self, database): self.database, self.who, self.closed = database, {}, False

    @contextlib.contextmanager
    def transaction(self):
        """One inside another is a mistake: the second would wait for a connection that the first one holds."""
        if self.database.writing: raise AssertionError("a write inside a write")
        self.database.writing, before = True, copy.deepcopy(self.database.kept)
        try: yield
        except BaseException: self.database.kept = before; raise
        finally: self.who, self.database.writing = {}, False

    def close(self): self.closed = True

    def execute(self, sql, values=()):
        """Of several calls in one question, the one it takes its rows FROM; else, joined by OR or coalesce, the first that says something."""
        if table := TABLE.search(sql):
            verb = (table[1] or table[2] or "select").lower()
            if verb in TABLES[table[3]]: return _said([_named(row) for row in self.database.answer_of_table("%s_%s" % (verb, table[3]), values, self.who)])
        calls = [*CALL.finditer(sql)]
        if not calls and OF_POSTGRES.match(sql): return _said([])
        calls = [call for call in calls if sql[:call.start()].rstrip().endswith(("FROM", "JOIN"))] or calls
        if not calls or any(call[1] not in FUNCTIONS for call in calls):
            raise AssertionError("the API may not ask the database this: %s" % " ".join(sql.split())[:200])
        for call in calls:
            said = self._calls(call, sql, values)
            if said.rowcount and said.fetchone()[0]: break
        return said

    def _calls(self, call, sql, values):
        function, inside, called = call.groups()
        first = sql[:call.start()].count("%s")
        arguments = _arguments(function, inside, values[first:first + inside.count("%s")])
        if function == "core_act_as": return self._acts(arguments)
        return _said([_row(row, function, called) for row in self.database.answer(function, arguments, self.who)])

    def _acts(self, said):
        """Who acts is said at the beginning of each write: it is part of every question after it, and none of its own. The examples say what may not be said so."""
        self.database.acted.append(SimpleNamespace(**{**dict.fromkeys(takes("core_act_as")), **said}))
        said = _without_nothing(with_names(said, self.database.names))
        known = self.database._example({**self.who, "calls": "core_act_as", "with": said})
        if known and "refuses" in known: raise Refused(known["refuses"])
        self.who = {OF_WHO_ACTS[name]: value for name, value in said.items() if name in OF_WHO_ACTS}
        if "as" in self.who: self.who["as"] = self.who["as"].removeprefix("$")
        return _said([_row(None, "core_act_as")])


def _said(rows): return SimpleNamespace(description=True, rowcount=len(rows), fetchall=lambda: rows, fetchone=lambda: rows[0] if rows else None)


def _without_nothing(asks):
    """Nobody and no said twice, once as null and once by leaving it out, are the same."""
    return {name: value for name, value in asks.items() if value is not None and value is not False}


def takes(function):
    """{name: type}, in the order of the contract."""
    said = (one.split(" DEFAULT ")[0].split(" ", 1) for one in FUNCTIONS[function]["takes"].split(", ") if one)
    return {name.strip('"'): kind for name, kind in said}


def _arguments(function, inside, values):
    """{name: value}: said by name, or in the order in which the contract has them. What is json goes out as a text, and is read again."""
    kinds = takes(function)
    values, arguments = iter(values), {}
    for at, one in enumerate(part for part in re.split(r",\s*(?![^()]*\))", inside) if part.strip()):
        name, _, value = one.rpartition("=>")
        name = name.strip().strip('"') or list(kinds)[at]
        value = ([next(values)] if "ARRAY[" in value else next(values)) if "%s" in value else _written(value.strip())
        arguments[name] = json.loads(value) if kinds[name] in ("json", "jsonb") and isinstance(value, str) else value
    return arguments


def _written(value):
    """What stands in the question itself: a text in quotes, true, null, a number."""
    text = re.fullmatch(r"'(.*)'(?:::\w+)?", value)
    return text[1].replace("''", "'") if text else json.loads(value.lower())


def _row(row, function, called=None):
    """Read by place and by name. A function that gives one value gives a row of one, called as the question says or as the function is. "?" for a whole row
    is "?" in each column. A tuple is the row already."""
    if isinstance(row, tuple): return row
    gives = FUNCTIONS[function]["gives"]
    if row == examples.ANY and gives.startswith("TABLE"): named = {name: examples.ANY for name in _columns(gives)}
    elif gives.startswith(("TABLE", "core_")): named = row
    else: named = {called or function: row}
    return _named(named)


def _named(row): return namedtuple("Row", row)(**row) if isinstance(row, dict) else row


def _columns(gives): return [column.split(" ")[0].strip('"') for column in gives.removeprefix("TABLE (").removesuffix(")").split(", ")]
