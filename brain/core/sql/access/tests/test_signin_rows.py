"""What a sign-in keeps. If a way in led to somebody else, one would come in as them; if the last one went, nobody would come in as this person any more; if something
could be used twice, a stolen link would do."""
import json
from datetime import datetime, timedelta, timezone

from shared import postgres
from shared.stand import people
from shared.stand.database import fresh

ANNA, DANA, EVE = (people.id_of(name) for name in ("Anna", "Dana", "Eve"))                     # Dana keeps the Brain
FIRST, SECOND, PROGRAM = "1" * 64, "2" * 64, "a" * 64
NOTHING = {"right": "see", "groups": [], "connections": []}


def test_a_way_in_leads_to_one_person():
    stand = fresh("signin_ways")
    assert came_in(stand, FIRST, before=EVE) == EVE                                            # she was here before the ways were written down
    assert came_in(stand, FIRST, before=EVE) == EVE
    assert came_in(stand, SECOND, before=EVE) != EVE, "an id opened an Account that has ways in of its own"
    assert refused(stand, ANNA, "SELECT core_add_signin(%s, %s)", FIRST, way("1")) == "23505"
    assert refused(stand, ANNA, "SELECT core_account_behind(%s, NULL)", FIRST) == "42501"
    new = stand.together([lambda: came_in(stand, "3" * 64)] * 5)
    assert len(set(new)) == 1, "one person became several: %s" % new


def test_the_last_way_in_stays_and_a_program_goes_with_its_own():
    stand = fresh("signin_last")
    came_in(stand, FIRST, before=EVE)
    assert refused(stand, EVE, "SELECT core_add_signin(%s, %s)", SECOND, way("2"), fresh=False) == "VX004"
    ask(stand, EVE, "SELECT core_add_signin(%s, %s)", SECOND, way("2"))
    program = ask(stand, EVE, "SELECT core_let_program(%s, %s, 'A program', 'https://program.example.test', %s, %s)", EVE, PROGRAM, json.dumps(NOTHING), SECOND)

    assert refused(stand, ANNA, "SELECT core_end_signin(%s, %s)", EVE, FIRST) == "42501"
    came = stand.together([lambda key=key: refused(stand, EVE, "SELECT core_end_signin(%s, %s)", EVE, key) for key in (FIRST, SECOND)])
    assert sorted(came, key=str) == ["23514", None], came
    left = [row[0] for row in stand.owner.execute("SELECT key FROM pass WHERE account = %s AND said ? 'way'", (EVE,))]
    ended = at_signin(stand, "SELECT core_login_ended(%s, %s)", "9" * 64, program)
    assert len(left) == 1 and ended is (left == [FIRST])
    assert refused(stand, DANA, "SELECT core_end_signin(%s, %s)", EVE, left[0]) == "23514"


def test_used_once_and_over_everywhere():
    stand = fresh("signin_once")
    soon, far = (datetime.now(timezone.utc) + timedelta(days=days) for days in (1, 400))
    came = stand.together([lambda: at_signin(stand, "SELECT core_use_once(%s, %s)", "4" * 64, soon)] * 10)
    assert came.count(True) == 1 and came.count(False) == 9, came
    assert refused(stand, people.WORKER, "SELECT core_use_once(%s, %s)", "the text itself", soon, through="signin") == "22023"

    assert at_signin(stand, "SELECT core_login_ended(%s, %s)", "5" * 64, EVE) is False
    at_signin(stand, "SELECT core_end_login(%s, %s)", "5" * 64, far)
    assert at_signin(stand, "SELECT core_login_ended(%s, %s)", "5" * 64, EVE) is True
    assert refused(stand, ANNA, "SELECT core_end_login(%s, %s)", "6" * 64, soon) == "42501"


def test_a_code_opens_for_whoever_said_yes_and_once():
    stand = fresh("signin_code")
    code = "7" * 64
    assert at_signin(stand, "SELECT core_save_code(%s, %s, '{}')", code, datetime.now(timezone.utc) + timedelta(minutes=5)) is True
    use = lambda: at_signin(stand, "SELECT (SELECT account::text FROM core_use_code(%s))", code)
    assert use() is None
    assert [at_signin(stand, "SELECT core_approve_code(%s, %s)", code, who) for who in (EVE, ANNA)] == [True, False]
    came = stand.together([use] * 5)
    assert came.count(EVE) == 1 and came.count(None) == 4, came


def way(subject): return json.dumps({"kind": "ours", "service": "test", "issuer": "https://signin.example.test", "subject": subject, "address": "eve@example.test", "domain": None, "brought": False})


def came_in(stand, key, before=None): return at_signin(stand, "SELECT core_make_person(%s, %s, %s)::text", key, way(key[0]), before)


def ask(stand, account, sql, *values, through="browser", fresh=True):
    with stand.as_caller(account, through=through, fresh=fresh) as write:
        value = write.execute(sql, values).fetchone()
        return value and value[0]


def at_signin(stand, sql, *values): return ask(stand, people.WORKER, sql, *values, through="signin", fresh=False)


def refused(stand, *said, **how):
    try: ask(stand, *said, **how)
    except postgres.Error as error: return error.sqlstate
    return None


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"): test()
