"""A limit is exact, however many use it at once: it stands between a mistake and money. It runs on core/sql up to work."""

from shared import postgres
from shared.stand import people
from shared.stand.database import fresh

WHAT, MOST = "invites_a_day", 50                                 # the usual value of this Setting
SPEND = "SELECT core_spend(%s, %s)"


def test_forty_at_once_use_no_more_than_there_is():
    database, anna = fresh("limits", up_to="work"), people.id_of("Anna")

    def spend(how_much):
        with database.as_caller(anna) as write: write.execute(SPEND, (WHAT, how_much))

    came = database.together([lambda: spend(3)] * 40)
    refused = [one for one in came if isinstance(one, Exception)]
    assert all(isinstance(one, postgres.Error) and one.sqlstate == "VX001" for one in refused), refused
    assert len(came) - len(refused) == MOST // 3, "%d times three were let through" % (len(came) - len(refused))
    spend(MOST % 3)                                              # the rest is there: what was refused was not counted
    try: spend(1)
    except postgres.Error as error: assert error.sqlstate == "VX001", error
    else: raise AssertionError("one more than there is was let through")


if __name__ == "__main__":
    test_forty_at_once_use_no_more_than_there_is()
