"""What a person signed or confirmed counts once, for the very text, and only by their own hand. If not, somebody else says yes for them."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from shared import postgres
from shared.stand import people
from shared.stand.database import fresh

ANNA, EVE = people.id_of("Anna"), people.id_of("Eve")
CONFIRMED = "SELECT core_note_confirmed(%s, %s, %s)"
SIGNED = "SELECT core_note_signed(%s, %s)"


def test_an_answer_goes_to_the_text_that_waits():
    stand = fresh("confirmed")
    asked, body = question(stand, "a-request-0001", minutes=5)
    yes = answer(asked, body)
    assert refused(stand, ANNA, "browser", CONFIRMED, asked, 1, yes) == "42501"                # a page may stand in a browser of the main host
    assert refused(stand, EVE, "confirm", CONFIRMED, asked, 1, yes) == "42501"
    assert refused(stand, ANNA, "confirm", CONFIRMED, asked, 1, answer(asked, body + " ")) == "22023"
    assert refused(stand, ANNA, "confirm", CONFIRMED, asked, 2, yes) == "22023"
    assert refused(stand, ANNA, "confirm", CONFIRMED, asked, 1, answer(asked, body, "maybe")) == "22023"

    came = stand.together([lambda: refused(stand, ANNA, "confirm", CONFIRMED, asked, 1, yes)] * 5)
    assert sorted(came, key=str) == ["23505"] * 4 + [None], came


def test_too_late():
    stand = fresh("confirmed_late")
    asked, body = question(stand, "a-request-0002", minutes=-1)
    assert refused(stand, ANNA, "confirm", CONFIRMED, asked, 1, answer(asked, body)) == "23514"


def test_a_signature_is_used_once_and_by_its_signer():
    stand = fresh("signed")
    act = json.dumps({"hash": "b" * 64, "act": "write", "ops": 1, "relayed_by": None})
    assert refused(stand, EVE, "browser", SIGNED, act, ANNA) == "42501"
    assert refused(stand, ANNA, "asks", SIGNED, act, ANNA) == "42501"
    came = stand.together([lambda: refused(stand, ANNA, "browser", SIGNED, act, ANNA)] * 5)
    assert sorted(came, key=str) == ["23505"] * 4 + [None], came


def test_nobody_writes_such_a_fact_themselves():
    stand = fresh("confirmed_forged")
    for source in ("confirm", "sign", "signin", "consent"):
        assert refused(stand, ANNA, "browser", "INSERT INTO fact (node, body, source) VALUES (%s, '{}', %s) RETURNING id", ANNA, source), source


def question(stand, request, minutes):
    body = json.dumps({"kind": "Waiting", "what": "install", "request": request, "until": (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()})
    with stand.as_caller(ANNA, through="asks") as write: return str(write.execute("SELECT id FROM core_make_at(%s, %s)", ("yes:" + request, body)).fetchone()[0]), body


def answer(asked, body, choice="yes"):
    return json.dumps({"choice": choice, "approves": {"node": asked, "rev": 1, "hash": hashlib.sha256(body.encode()).hexdigest()}})


def refused(stand, account, through, sql, *values):
    try:
        with stand.as_caller(account, through=through) as write: write.execute(sql, values)
    except postgres.Error as error: return error.sqlstate
    return None


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"): test()
