"""What ended more than a year ago goes, and what lives never does: a live row that went would take a person's account from them."""
import time

from vexa_broker.ends import KEEP_S, end_rows
from vexa_broker.hooks.end_personal import end_personal
from test_hooks import hook  # noqa: F401 (the fixture)

OLD = time.time() - KEEP_S - 60


def test_only_what_is_over_for_a_year_goes(broker, stored_row):
    kept, gone = [], []
    for status, at, into in (("ready", OLD, kept), ("disconnected", OLD, kept), ("deleted", time.time(), kept), ("deleted", OLD, gone), ("awaiting_user", OLD, gone)):
        into.append(stored_row("google_calendar"))
        broker.sql("UPDATE connections SET status=?, created=?, touched=? WHERE id=?", (status, OLD, at, into[-1]))
    for name, revoked in (("lives", 0), ("ended now", time.time()), ("ended long ago", OLD)):
        broker.sql("INSERT INTO hooks(id, actor, created, revoked) VALUES (?, 'a', ?, ?)", (name, OLD, revoked))
    for name, expires in (("lives", time.time() + 60), ("ended long ago", OLD)):
        broker.sql("INSERT INTO sensor_grants(id, actor, connection, scope, created, expires) VALUES (?, 'a', 'c', 's', ?, ?)", (name, OLD, expires))
    for at in (OLD, time.time()): broker.sql("INSERT INTO audit(at, action) VALUES (?, 'made up')", (at,))
    end_rows(broker)
    assert {row["id"] for row in broker.sql("SELECT id FROM connections", rows=True)} == set(kept)
    assert {row["id"] for row in broker.sql("SELECT id FROM hooks", rows=True)} == {"lives", "ended now"}
    assert [row["id"] for row in broker.sql("SELECT id FROM sensor_grants", rows=True)] == ["lives"]
    assert broker.sql("SELECT COUNT(*) AS n FROM audit WHERE action='made up'", one=True)["n"] == 1


def test_an_address_of_a_connection_or_one_that_is_named_does_not_end_with_the_personal_ones(broker, hook):  # noqa: F811
    of_a_connection, named, _ = [hook()["hook_id"] for _ in range(3)]
    broker.sql("UPDATE hooks SET connection='calendar' WHERE id=?", (of_a_connection,))
    assert end_personal(broker, {named: {}}) == 1
    assert end_personal(broker, {named: {}}) == 0
    assert {row["id"] for row in broker.sql("SELECT id FROM hooks WHERE revoked=0", rows=True)} == {of_a_connection, named}
