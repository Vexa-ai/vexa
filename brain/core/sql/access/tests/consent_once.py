"""A yes lets its own person into its own Group, once, while it holds. Nothing else does, however many ask at the same moment. If not, somebody sees what is not theirs."""
import json
from datetime import datetime, timedelta, timezone

from shared import postgres
from shared.stand import people
from shared.stand.database import fresh

ANNA, CARL, EVE, BORIS, DANA, ACME = (people.id_of(name) for name in ("Anna", "Carl", "Eve", "Boris", "Dana", "Acme"))     # Dana keeps the Brain. Anna and Carl keep Acme, with Boris in a Group inside it; Eve has a Right in no Group of others
WORKER, NEW = people.WORKER, "somebody.new@example.test"


def test_a_yes_lets_in_once():
    stand = fresh("consent_once")
    assert refused(stand, EVE, "SELECT core_accept(%s)", ACME) == "42501"
    assert refused(stand, EVE, "SELECT core_invite(%s, %s)", ACME, EVE) == "42501"             # nobody asks to come into a Group they do not see
    ask(stand, ANNA, "SELECT core_invite(%s, %s)", ACME, EVE)
    assert refused(stand, CARL, "SELECT core_accept(%s)", ACME) is None and not is_in(stand, EVE)     # a Keeper brings in nobody who has not said yes
    assert ask(stand, EVE, "SELECT core_accept(%s)", ACME) == [EVE] and is_in(stand, EVE)

    ask(stand, EVE, "SELECT core_leave(%s)", ACME)
    assert refused(stand, EVE, "SELECT core_accept(%s)", ACME) == "42501", "one yes let somebody in twice"


def test_a_yes_that_does_not_hold_lets_nobody_in():
    stand = fresh("consent_over")
    late = datetime.now(timezone.utc)
    assert refused(stand, ANNA, "SELECT core_invite(%s, %s, %s)", ACME, EVE, late - timedelta(minutes=1)) == "22023"
    assert refused(stand, ANNA, "SELECT core_invite(%s, %s, %s)", ACME, EVE, late + timedelta(days=400)) == "22023"

    ask(stand, CARL, "SELECT core_invite(%s, %s)", ACME, EVE)
    ask(stand, CARL, "SELECT core_leave(%s)", ACME)                                            # whoever said it keeps the Group no longer
    assert refused(stand, EVE, "SELECT core_accept(%s)", ACME) == "42501"
    # what only asks a person says no yes for them
    assert refused(stand, ANNA, "SELECT core_invite(%s, %s)", ACME, EVE, through="asks") == "42501"


def test_ten_who_come_by_one_yes():
    stand = fresh("consent_race")
    ask(stand, ANNA, "SELECT core_invite(%s, %s)", ACME, EVE)
    came = stand.together([lambda: ask(stand, EVE, "SELECT core_accept(%s)", ACME)] * 10)
    assert sum(one == [EVE] for one in came) == 1, came
    assert stand.owner.execute("SELECT count(*) FROM fact WHERE node = %s AND body->>'op' = 'consent.used'", (EVE,)).fetchone()[0] == 1


def test_what_waits_for_an_address_goes_to_whoever_proves_it():
    stand = fresh("consent_address")
    handbook = people.id_of("Handbook")                                                        # it stands in Acme
    ask(stand, ANNA, "SELECT core_invite(%s, %s)", ACME, NEW)
    assert at_signin(stand, "SELECT core_waits_at(%s)", NEW) is True
    assert at_signin(stand, "SELECT core_account_at(%s)", NEW) is None

    assert not ask(stand, EVE, "SELECT core_may_see(%s)", handbook)
    assert str(at_signin(stand, "SELECT core_came_for(%s, %s)", NEW.upper(), EVE)) == EVE
    assert not ask(stand, EVE, "SELECT core_may_see(%s)", handbook) and not is_in(stand, EVE), "somebody was put into a Group who had not said yes"
    accepted = stand.together([lambda: ask(stand, EVE, "SELECT core_accept(%s)", ACME)] * 5)
    assert sorted(accepted) == [[]] * 4 + [[EVE]], accepted
    assert ask(stand, EVE, "SELECT core_may_see(%s)", handbook) and is_in(stand, EVE)
    assert at_signin(stand, "SELECT core_waits_at(%s)", NEW) is False
    at_signin(stand, MADE, KEY, way(NEW), EVE)
    try: at_signin(stand, "SELECT core_came_for(%s, %s)", NEW, BORIS)
    except postgres.Error as error: assert error.sqlstate == "23505"
    else: raise AssertionError("an address went to another person while its own one comes in by it")
    at_signin(stand, MADE, KEY, way("another@example.test"), EVE)                               # the service calls her so now, and her old mailbox has gone to Boris
    assert str(at_signin(stand, "SELECT core_came_for(%s, %s)", NEW, BORIS)) == BORIS == str(at_signin(stand, "SELECT core_account_at(%s)", NEW))


def test_what_was_taken_in_all_a_sign_in_does_not_give_back():
    stand = fresh("consent_all")
    at_signin(stand, MADE, KEY, way(NEW), EVE)
    assert sees_all(stand, EVE)
    assert ask(stand, DANA, "SELECT core_end_link(%s, %s, %s)", EVE, people.ALL, 2, fresh=True)
    at_signin(stand, MADE, KEY, way(NEW), EVE)
    assert not sees_all(stand, EVE), "the next sign-in let them in again"
    ask(stand, DANA, "SELECT core_invite(%s, %s)", people.ALL, EVE, fresh=True)
    assert ask(stand, EVE, "SELECT core_accept(%s)", people.ALL) == [EVE] and sees_all(stand, EVE)


def test_what_an_address_was_asked_before_its_person_left_lets_them_in_no_more():
    stand = fresh("consent_before")
    ask(stand, ANNA, "SELECT core_invite(%s, %s)", ACME, NEW)
    ask(stand, ANNA, "SELECT core_invite(%s, %s)", ACME, EVE)
    assert ask(stand, EVE, "SELECT core_accept(%s)", ACME) == [EVE]
    ask(stand, EVE, "SELECT core_leave(%s)", ACME)
    at_signin(stand, "SELECT core_came_for(%s, %s)", NEW, EVE)
    assert refused(stand, EVE, "SELECT core_accept(%s)", ACME) == "42501", "a yes from before they left let them in again"


def test_a_guest_opens_the_door_to_no_other_guest():
    stand = fresh("consent_guest")
    INVITE, LIMIT = "SELECT core_invite(%s, %s)", "SELECT core_set_setting('asks_of_a_stranger', %s)"
    assert ask(stand, DANA, "SELECT core_end_link(%s, %s, %s)", EVE, people.ALL, 2, fresh=True) and not sees_all(stand, EVE)
    groups = [str(ask(stand, EVE, "SELECT id FROM core_make_at(NULL, %s)", json.dumps({"kind": "Group", "name": "Choir %d" % n}))) for n in range(4)]
    for group in groups[:3]: ask(stand, EVE, INVITE, group, NEW); ask(stand, EVE, INVITE, group, BORIS)
    ask(stand, EVE, INVITE, groups[0], NEW)                                                     # once more into the same one
    for whom in (NEW, BORIS): assert refused(stand, EVE, INVITE, groups[3], whom) == "VX004", "one and the same was asked into more Groups than the Setting says"
    ask(stand, EVE, INVITE, groups[3], "another@example.test")

    ask(stand, DANA, LIMIT, "0", fresh=True)
    for whom in ("third@example.test", CARL): assert refused(stand, EVE, INVITE, groups[0], whom) == "VX004", "a guest asked somebody in"
    assert at_signin(stand, "SELECT core_waits_at(%s)", "third@example.test") is False
    ask(stand, ANNA, INVITE, ACME, "third@example.test")                                        # whoever has a Right in the whole Brain is no guest
    assert at_signin(stand, "SELECT core_waits_at(%s)", "third@example.test") is True


MADE, KEY = "SELECT core_make_person(%s, %s, %s)", "1" * 64


def way(address): return json.dumps({"kind": "ours", "service": "test", "issuer": "https://signin.example.test", "subject": "1", "address": address, "domain": None, "brought": False})


def sees_all(stand, who): return stand.owner.execute("SELECT NOT core_is_guest(%s)", (who,)).fetchone()[0]


def ask(stand, account, sql, *values, through="browser", fresh=False):
    with stand.as_caller(account, through=through, fresh=fresh) as write:
        value = write.execute(sql, values).fetchone()[0]
        return [str(one) for one in value] if isinstance(value, list) else value


def at_signin(stand, sql, *values): return ask(stand, WORKER, sql, *values, through="signin")


def refused(stand, *said, **how):
    try: ask(stand, *said, **how)
    except postgres.Error as error: return error.sqlstate
    return None


def is_in(stand, account): return stand.owner.execute("SELECT EXISTS (SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind IN (2, 3, 4))", (account, ACME)).fetchone()[0]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"): test()
