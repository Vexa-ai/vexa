"""Is an install answered as the contract says, when all of it is real: the address, the texts the API looks at, and the database that compares and writes?"""
import contextlib
import json
import re
import unittest

from core.api.nodes import yes
from core.api.request import outside
from core.api.request.forms import Caller
from core.api.server.tests.stand_in import NOW, SETTINGS, Server, key_of, login_of
from shared import postgres
from shared.contracts import examples
from shared.stand import people
from shared.stand.database import fresh

PRESSES = Caller(people.id_of("Dana"), "confirm", fresh=True)       # Dana keeps «all», and answers on the confirm page
YEAR = 365 * 86400


class AsTheApi:
    """The way of the API to a real database: as its own user, and with no pool."""

    def __init__(self, name): self.name = name

    @contextlib.contextmanager
    def connection(self, seconds):
        with postgres.connect(dbname=self.name) as connection:
            connection.execute("SET SESSION AUTHORIZATION core_app")
            yield connection


class Contract(Server):
    def answer(self, asks):
        """In a new database, after what the example says was before."""
        real, given, who, request = fresh("package"), asks["given"], asks["who"], dict(asks["request"])
        self.at(real, NOW)
        if "packages" in given: self.assertEqual(self.install("browser", {"packages": given["packages"], "only_these": ["new"]})["status"], 200)
        if request.get("seen") == examples.ANY:
            request["seen"] = self.install(who, {"packages": request["packages"], "group": request["group"], "try_only": True})["body"]["seen"]
        if "said" in given:
            waits = self.install(who, request)["body"]["waits"]
            if given["said"] == "no": yes.say_no(PRESSES, yes.what_waits(PRESSES, waits))
            else: self.at(real, NOW + YEAR)
        with somebody_else_at_it(real) if "another_runs" in given else contextlib.nullcontext(): return self.install(who, request)

    def at(self, real, now):
        outside.use(outside.Outside(database=AsTheApi(real.name), clock=lambda: now, chance=bytes, settings=SETTINGS))

    def install(self, who, request):
        self.login = login_of("Dana", again=True) if who == "browser" else None
        self.token = None if who in ("nobody", "browser") else key_of(who, "Dana")
        status, said = self.ask("POST", "/v1/install", request)
        return {"status": status, "body": said}

    def test_contract_package(self): examples.run("package", "core/sql/packages/install", self.answer, "asked")

    def test_what_a_package_says_the_database_takes_too(self):
        """The installer asks the form of the contract, and the database its own words: the two refuse the same."""
        base = fresh("package").owner

        def says(value):
            kind = {"kind": "Kind", "name": "Errand", "shape": "Kind/2", "fields": {"stage": {"type": "string"}, "title": {"type": "string"}}, **value}
            return base.execute("SELECT core_kind_wrong(%s::jsonb) IS NULL", (json.dumps(kind),)).fetchone()[0]

        def ties(value): return base.execute("SELECT core_link_wrong(%s::jsonb) IS NULL", (json.dumps(value),)).fetchone()[0]

        def sets(value): return base.execute("SELECT core_new_setting_wrong(%s::jsonb) IS NULL", (json.dumps(value),)).fetchone()[0]

        def is_time(value):
            form = {"fields": {"at": {"type": "string", "time": value["time"]}}}
            return base.execute("SELECT core_text_misses(%s::jsonb, %s::jsonb, NULL) = '{}'", (json.dumps({"kind": "Errand", "at": value["text"]}), json.dumps(form))).fetchone()[0]

        def declares(value):
            [(key, said)] = json.loads(re.sub(r'@seed:[^"]+', people.ALL, json.dumps(value))).items()
            return base.execute("SELECT core_declaration_wrong(%s, %s::jsonb, %s) IS NULL", (key, json.dumps(said), [people.ALL])).fetchone()[0]
        examples.run("package", "core/sql/packages/install", says, "kind_says")
        examples.run("package", "core/sql/packages/install", ties, "link_kind")
        examples.run("package", "core/sql/packages/install", declares, "declaration")
        examples.run("package", "core/sql/packages/install", sets, "setting")
        examples.run("package", "core/sql/packages/install", is_time, "time")


@contextlib.contextmanager
def somebody_else_at_it(real):
    """An install at «all» that is not done yet."""
    with real.owner.transaction():
        real.owner.execute("SELECT core_only_one_installs(%s, %s)", (people.id_of("Anna"), people.ALL))
        yield


if __name__ == "__main__": unittest.main()
