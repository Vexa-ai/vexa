"""Does a new Brain let its first person in, and nobody else? If not, nobody ever gets in. Asked in the order in which sign-in asks (core/api/signin)."""
import json
import os
import pathlib
import subprocess

from shared import postgres
from shared.stand.database import fresh

CREATE = pathlib.Path(__file__).resolve().parents[1] / "create"
NAME, ADDRESS, ANOTHER = "first_keeper_new", "dana@example.test", "eve@example.test"
WORKER = "00000000-0000-0000-0000-000000000002"


def test_whoever_proves_the_address_keeps_the_brain():
    brain = new_brain()
    assert at_signin(brain, "SELECT core_waits_at(%s)", ANOTHER) is False
    assert at_signin(brain, "SELECT core_waits_at(%s)", ADDRESS) is True

    eve, dana = person(brain, "e", ANOTHER), person(brain, "d", ADDRESS)
    assert at_signin(brain, "SELECT core_first_keeper(%s, %s)", eve, ANOTHER) is False
    assert at_signin(brain, "SELECT core_first_keeper(%s, %s)", dana, ADDRESS) is True
    assert keeps(brain, dana) and not keeps(brain, eve)

    # somebody keeps it now: the address makes nobody a Keeper a second time
    assert at_signin(brain, "SELECT core_first_keeper(%s, %s)", eve, ADDRESS) is False


def new_brain():
    """made by `create` as deploy does it, not taken from the stand: there somebody keeps «all» already"""
    server = fresh("first_keeper").owner
    server.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % NAME)
    server.execute("CREATE DATABASE %s" % NAME)
    subprocess.run([str(CREATE), NAME], env={**os.environ, "FIRST_KEEPER_EMAIL": ADDRESS}, check=True, timeout=120)
    return postgres.connect(dbname=NAME)


def at_signin(brain, sql, *values): return ask(brain, WORKER, "signin", sql, *values)


def ask(brain, account, through, sql, *values):
    with brain.transaction():
        brain.execute("SELECT core_act_as(account => %s, through => %s, fresh => %s)", (account, through, through == "browser"))
        return brain.execute(sql, values).fetchone()[0]


def person(brain, letter, address):
    way = {"kind": "open", "service": "test", "issuer": "https://signin.example.test", "subject": letter, "address": address, "domain": None, "brought": True}
    return at_signin(brain, "SELECT core_make_person(%s, %s, NULL)", letter * 64, json.dumps(way))


def keeps(brain, account): return ask(brain, account, "browser", "SELECT core_may('decide', core_all_group()) = 'yes'")


if __name__ == "__main__": test_whoever_proves_the_address_keeps_the_brain()
