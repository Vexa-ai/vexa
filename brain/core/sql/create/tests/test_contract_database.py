"""Does a real database keep the contract with the API: what it may call, and what each example says it is answered? And are the Facts it wrote meanwhile those of
the contract fact?"""
import datetime
import json
import pathlib
import re

from shared import postgres
from shared.contracts import examples
from shared.stand import nodes, people
from shared.stand.database import fresh

CONTRACT = json.loads((pathlib.Path(examples.__file__).parent / "database" / "api_may.json").read_text(encoding="utf-8"))["functions"]
IN_THE_BRAINS_NAME = r"^(core|setting|sign|signin|confirm|switch|turn|worker|install:.*|broker:.*)$"          # who may stand as the source of such a Fact
SAID_OF_WHO_ACTS = ("through", "fresh", "only_look", "at_group", "site")
GRANTED = """SELECT p.proname, pg_get_function_arguments(p.oid) FROM pg_proc p
              WHERE p.pronamespace = 'public'::regnamespace AND p.prorettype <> 'trigger'::regtype AND has_function_privilege('core_app', p.oid, 'EXECUTE')
                AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')"""


def test_the_api_may_call_these_and_no_other():
    given = {(name, in_one_form(takes)) for name, takes in fresh("contract").owner.execute(GRANTED)}
    said = {(name, in_one_form(function["takes"])) for name, function in CONTRACT.items()}
    assert given == said, "only the database: %s; only the contract: %s" % (sorted(given - said), sorted(said - given))


def test_contract_database_and_fact():
    """A Fact stays for good, so one in a wrong form could not be mended. All that the examples of the database left behind are looked at."""
    wrote = set()

    def answer_and_look(asks):
        database = fresh("contract")
        said = answer(database, asks)
        wrote.update(database.owner.execute("SELECT source, body::text FROM fact WHERE source ~ %s", (IN_THE_BRAINS_NAME,)).fetchall())
        return said

    examples.run("database", "core/sql/create", answer_and_look, "call")
    examples.wrote("fact", "core/sql/create", "fact.schema.json#/$defs/fact", [{"source": source, "body": json.loads(body)} for source, body in sorted(wrote)])


def test_contract_of_the_report():
    """What the database says of itself, asked by the one user who may."""
    reader = fresh("contract").owner

    def ask(asks):
        question = "SELECT * FROM %s(%s)" % (asks["calls"], ", ".join("%s => %%s" % name for name in asks["with"]))
        try: found = reader.execute(question, tuple(asks["with"].values()))
        except postgres.Error as no: return {"refuses": no.sqlstate}
        return {"rows": [{column: plain(value, {}) for column, value in zip(found.description, row)} for row in found.fetchall()]}

    reader.execute("SET SESSION AUTHORIZATION core_reader")
    examples.run("database", "core/sql/create", ask, "report")


def answer(database, asks):
    """what a database in which nothing else was done says to this call; of a refusal the code, and what else the example names"""
    known = names()
    for before in asks.get("first", []):
        if "writes" in before: put_row(database, before, known)
        else: gave = call(database, before, known)
        if "named" in before: known.update(called_so(before["named"], gave[0], known))
    try: return {"rows": call(database, asks, known)}
    except postgres.Error as refusal:
        said = {"refuses": refusal.sqlstate, "constraint": refusal.constraint, "detail": as_json(refusal.detail)}
        return {word: value for word, value in said.items() if word == "refuses" or word in examples.answer("database", asks)}


def call(database, asks, known):
    function, types = CONTRACT[asks["calls"]], types_of(CONTRACT[asks["calls"]]["takes"])
    arguments = ", ".join('"%s" => %%s::%s' % (name, types[name]) for name in asks["with"])
    values = [json.dumps(put(v, known)) if types[name] in ("json", "jsonb") and v is not None else put(v, known) for name, v in asks["with"].items()]
    with as_said(database, asks, known) as write:
        found = write.execute("SELECT * FROM %s(%s)" % (asks["calls"], arguments), values)
        columns, rows = found.description, found.fetchall()
    if function["gives"].startswith(("TABLE", "core_")): return [{c: plain(v, known) for c, v in zip(columns, row)} for row in rows]
    return [None if function["gives"] == "void" else plain(value, known) for value, in rows]


def put_row(database, before, known):
    """a new row, written by whoever the example says; the columns and the table are names of the contract"""
    row = {column: json.dumps(v) if isinstance(v, (dict, list)) else v for column, v in put(before["with"], known).items()}
    with as_said(database, before, known) as write:
        write.execute("INSERT INTO %s (%s) VALUES (%s)" % (before["writes"], ", ".join(row), ", ".join(["%s"] * len(row))), list(row.values()))


def as_said(database, asks, known):
    """without `through` nothing is said of who acts"""
    who = {key: put(asks[key], known) for key in SAID_OF_WHO_ACTS if key in asks}
    if who: who["account"] = put("$" + asks["as"], known) if asks.get("as") else None
    return database.as_caller(**who) if who else database.as_nobody_said()


# ---- names and ids

def called_so(named, first, known):
    """{name: what a call gave}. By one name the value, or of a row its `id`; by more the columns the example says"""
    if isinstance(named, dict): return {name: put(first[column], known) for name, column in named.items()}
    return {named: put(first["id"] if isinstance(first, dict) else first, known)}


def names():
    """what `$` and a name stand for"""
    now = datetime.datetime.now(datetime.timezone.utc)
    there = {name: one["id"] for name, one in {**people.accounts(), **nodes.nodes()}.items()}
    return {**there, "in a minute": (now + datetime.timedelta(minutes=1)).isoformat(), "in a year": (now + datetime.timedelta(days=365)).isoformat()}


def put(value, known):
    """the names of an example become ids, the longest first: «Acme Sales» begins with «Acme»"""
    if isinstance(value, list): return [put(v, known) for v in value]
    if isinstance(value, dict): return {put(k, known): put(v, known) for k, v in value.items()}
    if isinstance(value, str) and "$" in value:
        for name in sorted(known, key=len, reverse=True): value = value.replace("$" + name, known[name])
    return value


def plain(value, known):
    """and the ids of an answer become names"""
    if isinstance(value, list): return [plain(v, known) for v in value]
    if isinstance(value, dict): return {k: plain(v, known) for k, v in value.items()}
    if value is None or isinstance(value, (bool, int, float)): return value
    return next(("$" + name for name, one in known.items() if one == str(value)), str(value))


# ---- how the contract writes what a function takes

def types_of(takes):
    """{name: type}"""
    return {name.strip('"'): kind for name, kind in (one.split(" DEFAULT ")[0].split(" ", 1) for one in takes.split(", ") if one)}


def in_one_form(takes):
    """PostgreSQL writes the long names of types, and a usual value with its type: what counts is that there is one"""
    takes = re.sub(r"\bint\b", "integer", re.sub(r"\btimestamptz\b", "timestamp with time zone", takes))
    return re.sub(r" DEFAULT [^,]+", " DEFAULT", takes).replace('"', "")


def as_json(text):
    try: return json.loads(text) if text else None
    except ValueError: return text


if __name__ == "__main__":
    test_the_api_may_call_these_and_no_other()
    test_contract_database_and_fact()
    test_contract_of_the_report()
